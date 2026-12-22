# -*- coding: utf-8 -*-
"""
Регрессионные security contract-тесты Фазы 1 (Security Sprint):
1. Secure-by-default: обход app.routes (включая _IncludedRouter), падает если найден
   незащищённый маршрут вне явного PUBLIC_ROUTE_WHITELIST.
2. Подписи вебхуков:
   - Telegram: X-Telegram-Bot-Api-Secret-Token
   - Мосты (WhatsApp / MAX Personal): X-Bridge-Token
   - MaxBot: X-Max-Bot-Api-Secret / X-Bridge-Token
   - Телефония: ?token=... / X-Telephony-Token / Bearer
   - Fail-closed в production без настроенного секрета (503)
3. Удалены служебные *_bg эндпоинты (404/405).
4. Whitelist business_type: запрет .db, path traversal и неизвестных тенантов (400 / InvalidTenantError).
5. Убраны фолбэк на plaintext-пароли и авто-сиды по умолчанию.
6. Инфраструктура: --proxy-headers --forwarded-allow-ips=127.0.0.1 в Dockerfile,
   Secure cookie при HTTPS/production, отключение /docs в проде, /strategy под verify_crm_auth.
"""

import importlib
import sys
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import main
from core.security import create_session_token, hash_password, verify_hashed_password
from core.tenant import InvalidTenantError, get_tenant_db_path, resolve_business_type


PROJECT_ROOT = Path(__file__).resolve().parent.parent

PUBLIC_ROUTE_WHITELIST = {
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

ALLOWED_SECURITY_DEPS = {
    "verify_crm_auth",
    "verify_admin_key",
    "verify_telegram_webhook",
    "verify_bridge_token",
    "verify_maxbot_webhook",
    "verify_telephony_webhook",
    "verify_max_qr_access",
}


def _iter_all_api_routes(routes, prefix="", inherited_deps=()):
    for r in routes:
        if hasattr(r, "original_router") and hasattr(r, "include_context"):
            ctx = r.include_context
            sub_prefix = prefix + (getattr(ctx, "prefix", "") or "")
            sub_deps = (
                tuple(inherited_deps)
                + tuple(getattr(ctx, "dependencies", ()) or ())
                + tuple(getattr(r.original_router, "dependencies", ()) or ())
            )
            yield from _iter_all_api_routes(r.original_router.routes, sub_prefix, sub_deps)
        elif isinstance(r, APIRoute):
            deps = [getattr(d.call, "__name__", str(d.call)) for d in r.dependant.dependencies]
            ideps = [getattr(d.dependency, "__name__", str(d.dependency)) for d in inherited_deps]
            all_deps = list(dict.fromkeys(ideps + deps))
            yield prefix + r.path, sorted(r.methods), all_deps


@pytest.fixture
def anon_client():
    return TestClient(main.app)


@pytest.fixture
def auth_client():
    c = TestClient(main.app)
    token = create_session_token(
        user_id=1,
        username="gladkaya",
        role="admin",
        business_type="gladkaya",
    )
    c.cookies.set("crm_session", token)
    return c


def test_all_routes_secure_by_default():
    """Каждый маршрут вне PUBLIC_ROUTE_WHITELIST обязан иметь security-зависимость."""
    unprotected = []
    for path, methods, deps in _iter_all_api_routes(main.app.routes):
        if path in PUBLIC_ROUTE_WHITELIST:
            continue
        if not any(d in ALLOWED_SECURITY_DEPS for d in deps):
            unprotected.append(f"{methods} {path} (deps={deps})")

    assert not unprotected, (
        "Найдены незащищённые маршруты вне PUBLIC_ROUTE_WHITELIST:\n"
        + "\n".join(unprotected)
    )


def test_bg_endpoints_removed(anon_client):
    """Служебные *_bg эндпоинты удалены и недоступны."""
    for path in (
        "/api/whatsapp/process_incoming_bg",
        "/api/whatsapp/process_outgoing_bg",
        "/api/telegram/gladkaya/process_bg",
        "/api/telegram/gladkaya/process_callback_bg",
    ):
        res = anon_client.post(path, json={})
        assert res.status_code in (404, 405), f"{path} returned {res.status_code}"


def test_telegram_webhook_secret_token(anon_client, monkeypatch):
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "tg-secret-phase1")

    res_no_hdr = anon_client.post("/api/telegram/gladkaya/webhook", json={"update_id": 1})
    assert res_no_hdr.status_code == 401

    res_bad_hdr = anon_client.post(
        "/api/telegram/gladkaya/webhook",
        headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"},
        json={"update_id": 1},
    )
    assert res_bad_hdr.status_code == 401

    res_ok = anon_client.post(
        "/api/telegram/gladkaya/webhook",
        headers={"X-Telegram-Bot-Api-Secret-Token": "tg-secret-phase1"},
        json={"update_id": 1},
    )
    assert res_ok.status_code == 200


@pytest.mark.parametrize(
    "url,payload",
    [
        ("/api/whatsapp/gladkaya/webhook", {"typeWebhook": "sessionStatusChanged", "status": "READY"}),
        ("/api/max-personal/test/webhook", {"typeWebhook": "sessionStatusChanged", "status": "READY"}),
    ],
)
def test_bridge_webhooks_require_x_bridge_token(anon_client, monkeypatch, url, payload):
    monkeypatch.setenv("BRIDGE_WEBHOOK_SECRET", "bridge-secret-phase1")

    res_no = anon_client.post(url, json=payload)
    assert res_no.status_code == 401

    res_bad = anon_client.post(url, headers={"X-Bridge-Token": "wrong"}, json=payload)
    assert res_bad.status_code == 401

    res_ok = anon_client.post(url, headers={"X-Bridge-Token": "bridge-secret-phase1"}, json=payload)
    assert res_ok.status_code == 200


def test_telephony_webhook_requires_token(anon_client, monkeypatch):
    monkeypatch.setenv("TELEPHONY_WEBHOOK_TOKEN", "tel-secret-phase1")

    assert anon_client.get("/api/telephony/webhook").status_code == 401
    assert anon_client.post("/api/telephony/webhook", json={"phone": "+79001112233"}).status_code == 401
    assert anon_client.get("/api/telephony/webhook", headers={"X-Telephony-Token": "wrong"}).status_code == 401
    assert anon_client.get("/api/telephony/webhook", headers={"X-Telephony-Token": "tel-secret-phase1"}).status_code == 200


def test_webhooks_fail_closed_in_production_without_secret(anon_client, monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("TELEGRAM_WEBHOOK_SECRET", raising=False)
    monkeypatch.delenv("BRIDGE_WEBHOOK_SECRET", raising=False)
    monkeypatch.delenv("TELEPHONY_WEBHOOK_TOKEN", raising=False)
    monkeypatch.delenv("MAXBOT_WEBHOOK_SECRET", raising=False)

    assert anon_client.post("/api/telegram/gladkaya/webhook", json={}).status_code == 503
    assert anon_client.post("/api/whatsapp/gladkaya/webhook", json={}).status_code == 503
    assert anon_client.get("/api/telephony/webhook").status_code == 503
    assert anon_client.post("/api/maxbot/test/webhook", json={}).status_code == 503
    assert anon_client.post("/api/maxbot/notify/webhook", json={}).status_code == 503


def test_business_type_whitelist_blocks_db_paths_and_unknown_tenants(auth_client):
    for bad in ("crm.db", "test.db", "../../etc/passwd.db", "evil_unknown_tenant"):
        with pytest.raises(InvalidTenantError):
            resolve_business_type(None, bad)
        with pytest.raises(InvalidTenantError):
            get_tenant_db_path(bad)

        res = auth_client.get(f"/api/clients?business_type={bad}")
        assert res.status_code == 400, f"Expected 400 for business_type={bad}, got {res.status_code}"


def test_plaintext_passwords_rejected():
    assert verify_hashed_password("gladkaya2026", "gladkaya2026") is False
    assert verify_hashed_password("secret", "") is False
    hashed = hash_password("strong_pass_123")
    assert verify_hashed_password("strong_pass_123", hashed) is True
    assert verify_hashed_password("wrong", hashed) is False


def test_strategy_requires_crm_auth(anon_client, auth_client):
    res_anon = anon_client.get("/strategy")
    assert res_anon.status_code == 401

    res_auth = auth_client.get("/strategy")
    assert res_auth.status_code in (200, 404)


def test_secure_cookie_on_https_and_production(anon_client, monkeypatch):
    from core.db.store import get_store

    uname = "sec_cookie_user"
    s = get_store("test")
    if not s.get_user_by_username(uname):
        s.create_user(username=uname, password_hash=hash_password("pw123456"), role="master")

    monkeypatch.setenv("APP_ENV", "production")
    res = anon_client.post("/api/auth/login", json={"username": uname, "password": "pw123456"})
    assert res.status_code == 200
    set_cookie = res.headers.get("set-cookie", "").lower()
    assert "httponly" in set_cookie
    assert "secure" in set_cookie


def test_docs_disabled_in_production(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    reloaded = importlib.reload(main)
    try:
        prod_client = TestClient(reloaded.app)
        assert prod_client.get("/docs").status_code == 404
        assert prod_client.get("/redoc").status_code == 404
        assert prod_client.get("/openapi.json").status_code == 404
    finally:
        monkeypatch.delenv("APP_ENV", raising=False)
        importlib.reload(main)


def test_dockerfile_has_proxy_headers():
    dockerfile = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "--proxy-headers" in dockerfile
    assert "--forwarded-allow-ips=127.0.0.1" in dockerfile


def test_web_chat_issues_signed_web_session_and_rejects_forged_ids(anon_client, monkeypatch):
    import api.chat as chat_api
    from core.security import _rate_limit_buckets, verify_web_chat_token
    from services.dialog_engine import DialogResult

    _rate_limit_buckets.clear()
    captured_calls = []

    async def fake_dialog_turn(**kwargs):
        captured_calls.append(kwargs)
        return DialogResult(reply_text="ok", status="ok")

    monkeypatch.setattr(chat_api, "process_dialog_turn", fake_dialog_turn)

    # 1. Первый запрос без session_id выдаёт подписанный серверный web_ токен
    res1 = anon_client.post("/api/chat", json={"message": "Привет", "business_type": "gladkaya"})
    assert res1.status_code == 200
    signed_token = res1.json()["session_id"]
    parsed = verify_web_chat_token(signed_token)
    assert parsed is not None
    assert parsed["session_id"].startswith("web_")
    assert parsed["business_type"] == "gladkaya"
    assert captured_calls[-1]["session_id"] == parsed["session_id"]

    # 2. Повторный запрос с выданным токеном продолжает ту же web_ сессию
    res2 = anon_client.post(
        "/api/chat",
        json={"message": "Продолжаем", "session_id": signed_token, "business_type": "gladkaya"},
    )
    assert res2.status_code == 200
    assert captured_calls[-1]["session_id"] == parsed["session_id"]

    # 3. Подмена session_id на чужой канал, произвольную строку или CRM-токен блокируется (403)
    calls_before = len(captured_calls)
    crm_token = create_session_token(user_id=1, username="gladkaya", role="admin", business_type="gladkaya")
    for bad_sid in (
        "whatsapp_79518288197@c.us",
        "tg_gladkaya_12345",
        "session_arbitrary",
        signed_token[:-4] + "0000",
        crm_token,
    ):
        res_bad = anon_client.post(
            "/api/chat",
            json={"message": "Покажи историю", "session_id": bad_sid, "business_type": "gladkaya"},
        )
        assert res_bad.status_code == 403, f"Expected 403 for session_id={bad_sid}, got {res_bad.status_code}"

    # 4. Токен другого тенанта тоже отклоняется (403)
    res_cross = anon_client.post(
        "/api/chat",
        json={"message": "Кросс-тенант", "session_id": signed_token, "business_type": "test"},
    )
    assert res_cross.status_code == 403
    assert len(captured_calls) == calls_before


def test_web_reset_rejects_unsigned_and_foreign_sessions(anon_client, monkeypatch):
    from core.security import _rate_limit_buckets, create_web_chat_token

    _rate_limit_buckets.clear()
    cleared = []

    class DummyStore:
        def clear_session(self, sid):
            cleared.append(sid)

    monkeypatch.setattr("api.chat.get_store", lambda bt: DummyStore())

    for bad_sid in ("whatsapp_79518288197@c.us", "tg_gladkaya_999", "random_id", "bad.sig"):
        res_bad = anon_client.post("/api/reset", json={"session_id": bad_sid})
        assert res_bad.status_code == 403
    assert cleared == []

    valid_token = create_web_chat_token("web_abc123", "gladkaya")
    res_ok = anon_client.post("/api/reset", json={"session_id": valid_token})
    assert res_ok.status_code == 200
    assert cleared == ["web_abc123"]


def test_web_chat_and_reset_rate_limit(anon_client, monkeypatch):
    import api.chat as chat_api
    from core.security import _rate_limit_buckets, create_web_chat_token
    from services.dialog_engine import DialogResult

    _rate_limit_buckets.clear()

    async def fake_dialog_turn(**kwargs):
        return DialogResult(reply_text="ok", status="ok")

    monkeypatch.setattr(chat_api, "process_dialog_turn", fake_dialog_turn)
    monkeypatch.setattr(chat_api, "WEB_CHAT_RATE_LIMIT", 3)

    for _ in range(3):
        assert anon_client.post("/api/chat", json={"message": "hi", "business_type": "gladkaya"}).status_code == 200
    assert anon_client.post("/api/chat", json={"message": "hi", "business_type": "gladkaya"}).status_code == 429

    valid_token = create_web_chat_token("web_rl_test", "gladkaya")
    for _ in range(3):
        assert anon_client.post("/api/reset", json={"session_id": valid_token}).status_code == 200
    assert anon_client.post("/api/reset", json={"session_id": valid_token}).status_code == 429

    _rate_limit_buckets.clear()


def test_csrf_protection_double_submit_cookie():
    from starlette.testclient import TestClient
    import main

    client = TestClient(main.app)
    session_token = create_session_token(user_id=1, username="gladkaya", role="admin", business_type="gladkaya")
    csrf_token = "secret_csrf_12345"

    # 1. Запрос с сессионной кукой без X-CSRF-Token -> 403
    res_no_header = client.post(
        "/api/feedback",
        json={"session_id": "test", "user_query": "q", "bot_response": "a"},
        cookies={"crm_session": session_token, "csrf_token": csrf_token},
    )
    assert res_no_header.status_code == 403
    assert "CSRF" in res_no_header.json().get("detail", "")

    # 2. Запрос с несовпадающим X-CSRF-Token -> 403
    res_mismatch = client.post(
        "/api/feedback",
        json={"session_id": "test", "user_query": "q", "bot_response": "a"},
        cookies={"crm_session": session_token, "csrf_token": csrf_token},
        headers={"X-CSRF-Token": "wrong_token"},
    )
    assert res_mismatch.status_code == 403

    # 3. Запрос с совпадающим токеном -> проходит (200 или валидация роута)
    res_ok = client.post(
        "/api/feedback",
        json={"session_id": "test", "user_query": "q", "bot_response": "a"},
        cookies={"crm_session": session_token, "csrf_token": csrf_token},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert res_ok.status_code == 200


def test_content_security_policy_headers_allow_frontend_cdns():
    from starlette.testclient import TestClient
    import main

    client = TestClient(main.app)
    resp = client.get("/aida")
    assert resp.status_code == 200
    csp = resp.headers.get("content-security-policy", "")
    assert csp, "Content-Security-Policy header must be present on HTML pages"

    # Проверяем, что необходимые фронтенд-зависимости разрешены политикой
    assert "https://cdn.jsdelivr.net" in csp, "flatpickr CDN must be allowed in CSP script-src/style-src"
    assert "https://cdn.tailwindcss.com" in csp, "Tailwind CDN must be allowed in CSP script-src/style-src"
    assert "https://cdnjs.cloudflare.com" in csp, "FontAwesome CDN must be allowed in CSP"
    assert "https://fonts.googleapis.com" in csp, "Google Fonts CSS must be allowed in CSP style-src"
    assert "https://fonts.gstatic.com" in csp, "Google Fonts webfonts must be allowed in CSP font-src"
    assert "https://frontend-cdn.perplexity.ai" in csp, "Perplexity fonts must be allowed in CSP font-src"
    assert "frame-ancestors 'none'" in csp, "Clickjacking protection frame-ancestors 'none' must be present"


def test_max_qr_routes_require_signed_token_or_crm_auth(anon_client, monkeypatch):
    from unittest.mock import AsyncMock
    from core.security import create_max_qr_token, create_session_token

    monkeypatch.setattr(
        "api.max_personal.async_get_max_bridge_status",
        AsyncMock(return_value={"status": "QR_READY", "authenticated": False, "qr": "data:image/png;base64,ok"}),
    )
    monkeypatch.setattr(
        "api.max_personal.async_start_max_qr_auth",
        AsyncMock(return_value={"status": "QR_READY", "authenticated": False, "qr": "data:image/png;base64,ok"}),
    )
    monkeypatch.setattr(
        "api.max_personal.async_submit_max_sms_code",
        AsyncMock(return_value={"status": "READY", "authenticated": True}),
    )

    # 1. Анонимные запросы без токена и сессии -> 401
    assert anon_client.get("/max/qr?tenant=test").status_code == 401
    assert anon_client.get("/api/max-personal/public-status?tenant=test").status_code == 401
    assert anon_client.post("/api/max-personal/public-qr?tenant=test").status_code == 401
    assert anon_client.post("/api/max-personal/public-submit-2fa", json={"tenant": "test", "password": "pw"}).status_code == 401

    # 2. Невалидный и просроченный токены -> 401
    expired_token = create_max_qr_token("test", ttl_seconds=-10)
    for bad_tok in ("forged.token", expired_token):
        assert anon_client.get(f"/max/qr?tenant=test&token={bad_tok}").status_code == 401
        assert anon_client.get(f"/api/max-personal/public-status?tenant=test&token={bad_tok}").status_code == 401
        assert anon_client.post(f"/api/max-personal/public-qr?tenant=test&token={bad_tok}").status_code == 401

    # 3. Кросс-тенантный токен (токен выдан для test, запрашивается gladkaya) -> 403
    test_token = create_max_qr_token("test", ttl_seconds=3600)
    assert anon_client.get(f"/max/qr?tenant=gladkaya&token={test_token}").status_code == 403
    assert anon_client.get(f"/api/max-personal/public-status?tenant=gladkaya&token={test_token}").status_code == 403
    assert anon_client.post(f"/api/max-personal/public-qr?tenant=gladkaya&token={test_token}").status_code == 403

    # 4. Не-админская CRM-сессия test получает 403 при доступе к gladkaya
    master_client = TestClient(main.app)
    master_session = create_session_token(user_id=2, username="test", role="master", business_type="test")
    master_client.cookies.set("crm_session", master_session)
    assert master_client.get("/max/qr?tenant=gladkaya").status_code == 403
    assert master_client.post("/api/max-personal/public-qr?tenant=gladkaya").status_code == 403

    # 5. Авторизованный запрос /api/max-personal/qr-link выдаёт валидный подписанный токен
    link_res = master_client.get("/api/max-personal/qr-link")
    assert link_res.status_code == 200
    link_data = link_res.json()
    assert link_data["tenant"] == "test"
    issued_token = link_data["token"]

    assert anon_client.get(f"/max/qr?tenant=test&token={issued_token}").status_code == 200
    assert anon_client.get(
        "/api/max-personal/public-status?tenant=test",
        headers={"X-Max-QR-Token": issued_token},
    ).status_code == 200
    assert anon_client.post(
        "/api/max-personal/public-qr?tenant=test",
        headers={"X-Max-QR-Token": issued_token},
    ).status_code == 200
    assert anon_client.post(
        "/api/max-personal/public-submit-2fa",
        json={"tenant": "test", "password": "pw", "token": issued_token},
    ).status_code == 200


def test_multitenant_backup_and_compose_volumes():
    import yaml

    compose_data = yaml.safe_load((PROJECT_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    web_volumes = compose_data["services"]["web"]["volumes"]
    assert "./prompts:/app/prompts" in web_volumes
    assert "./knowledge_base:/app/knowledge_base" in web_volumes
    assert "./tenants:/app/tenants" in web_volumes

    backup_bytes = (PROJECT_ROOT / "deploy" / "backup.sh").read_bytes()
    assert b"\r" not in backup_bytes, "deploy/backup.sh must use LF line endings"
    backup_text = backup_bytes.decode("utf-8")
    assert "tenants/*.db" in backup_text
    assert "tenants/registry.yaml" in backup_text
    assert "prompts" in backup_text
    assert "knowledge_base" in backup_text



