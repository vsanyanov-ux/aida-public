# -*- coding: utf-8 -*-
"""
Регрессионные Golden-тесты безопасности (Bugfix Flywheel):
1. Блокировка дефолтного/слабого пароля встроенного аккаунта 'admin' и проверка в System Doctor.
2. Изоляция тенантов (anti-IDOR) и маскирование sms_api_key в api/telephony.py.
3. Защита от SSRF в POST /api/quality/alert/test и services/quality_alert_service.py.
4. Авторизация по X-Bridge-Token на внутренних мостах (max_bridge, whatsapp_service, max_personal_service).
"""

import socket
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from core.security import create_session_token, generate_csrf_token
from main import app

def _make_client(username: str | None = None, role: str = "master", business_type: str = "test", user_id: int = 10):
    c = TestClient(app)
    headers = {}
    if username:
        token = create_session_token(
            user_id=user_id,
            username=username,
            role=role,
            business_type=business_type,
        )
        csrf = generate_csrf_token()
        c.cookies.set("crm_session", token)
        c.cookies.set("csrf_token", csrf)
        headers["X-CSRF-Token"] = csrf
    return c, headers


# ── 1. DEFAULT ADMIN PASSWORD & DOCTOR CHECK ─────────────────────────────────

def test_admin_login_blocked_when_password_unset_or_default(monkeypatch):
    """Без явно заданного стойкого ADMIN_CRM_PASSWORD вход admin/admin должен быть заблокирован (401)."""
    monkeypatch.delenv("ADMIN_CRM_PASSWORD", raising=False)
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)

    c, _ = _make_client()
    res = c.post("/api/auth/login", json={"username": "admin", "password": "admin"})
    assert res.status_code == 401

    monkeypatch.setenv("ADMIN_CRM_PASSWORD", "admin")
    res_default = c.post("/api/auth/login", json={"username": "admin", "password": "admin"})
    assert res_default.status_code == 401


def test_admin_login_succeeds_only_with_strong_configured_password(monkeypatch):
    """При заданном стойком ADMIN_CRM_PASSWORD вход работает только с верным паролем."""
    monkeypatch.setenv("ADMIN_CRM_PASSWORD", "Sup3r!StrongAdmin2026")
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)

    c, _ = _make_client()
    bad = c.post("/api/auth/login", json={"username": "admin", "password": "wrong_password"})
    assert bad.status_code == 401

    ok = c.post("/api/auth/login", json={"username": "admin", "password": "Sup3r!StrongAdmin2026"})
    assert ok.status_code == 200
    assert ok.json()["user"]["role"] == "admin"


def test_doctor_flags_weak_or_missing_admin_password_in_production(monkeypatch):
    """System Doctor должен выдавать CRITICAL в production при пустом или дефолтном ADMIN_CRM_PASSWORD."""
    from core.doctor import check_security_and_compliance

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SESSION_SECRET_KEY", "a" * 64)
    monkeypatch.setenv("ADMIN_CRM_PASSWORD", "admin")

    checks = check_security_and_compliance()
    admin_check = next(c for c in checks if c.name == "Admin CRM Password")
    assert admin_check.passed is False
    assert admin_check.severity == "CRITICAL"

    monkeypatch.setenv("ADMIN_CRM_PASSWORD", "StrongProdPass!2026")
    checks_ok = check_security_and_compliance()
    admin_check_ok = next(c for c in checks_ok if c.name == "Admin CRM Password")
    assert admin_check_ok.passed is True


# ── 2. TELEPHONY TENANT ISOLATION (ANTI-IDOR) & KEY MASKING ─────────────────

def test_telephony_blocks_cross_tenant_read_and_write():
    """Пользователь кабинета 'test' не может читать или менять настройки телефонии 'gladkaya'."""
    from database import get_store

    gladkaya_store = get_store("gladkaya")
    gladkaya_store.update_call_bridge_settings(
        "gladkaya",
        {"sms_api_key": "SECRET_GLADKAYA_KEY_9999", "message_template": "Original Gladkaya Template"},
    )

    test_client, test_headers = _make_client("test", "master", "test", user_id=2)

    # Попытка прочитать настройки gladkaya от имени test -> получает только test
    res_get = test_client.get("/api/telephony/settings?business_type=gladkaya")
    assert res_get.status_code == 200
    data = res_get.json()
    assert data["webhook_url"].endswith("business_type=test")
    assert "SECRET_GLADKAYA_KEY_9999" not in str(data)

    # Попытка перезаписать настройки gladkaya от имени test -> gladkaya остаётся нетронутой
    res_post = test_client.post(
        "/api/telephony/settings",
        json={
            "business_type": "gladkaya",
            "message_template": "HACKED PHISHING TEMPLATE",
            "sms_api_key": "ATTACKER_KEY_123456",
        },
        headers=test_headers,
    )
    assert res_post.status_code == 200

    gladkaya_after = gladkaya_store.get_call_bridge_settings("gladkaya")
    assert gladkaya_after["message_template"] == "Original Gladkaya Template"
    assert gladkaya_after["sms_api_key"] == "SECRET_GLADKAYA_KEY_9999"


def test_telephony_masks_sms_api_key_and_preserves_on_masked_resubmit():
    """GET /api/telephony/settings маскирует sms_api_key, а повторная отправка маски не затирает реальный ключ."""
    from database import get_store

    test_store = get_store("test")
    test_store.update_call_bridge_settings("test", {"sms_api_key": "LIVE_SMS_TOKEN_ABCDEF"})

    test_client, test_headers = _make_client("test", "master", "test", user_id=2)

    res_get = test_client.get("/api/telephony/settings")
    assert res_get.status_code == 200
    masked_key = res_get.json()["settings"]["sms_api_key"]
    assert masked_key == "LIVE...CDEF"
    assert "LIVE_SMS_TOKEN_ABCDEF" not in masked_key

    # Отправляем обратно замаскированный ключ при обновлении другого поля
    res_post = test_client.post(
        "/api/telephony/settings",
        json={"sms_api_key": masked_key, "rate_limit_minutes": 45},
        headers=test_headers,
    )
    assert res_post.status_code == 200
    assert test_store.get_call_bridge_settings("test")["sms_api_key"] == "LIVE_SMS_TOKEN_ABCDEF"


# ── 3. SSRF PROTECTION IN QUALITY ALERTS ─────────────────────────────────────

@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "http://whatsapp-bridge:3001/logout",
        "https://whatsapp-bridge:3001/logout",
        "http://max-bridge-test:3005/tenants/test/logout",
        "https://localhost/admin",
        "https://127.0.0.1:8080/api/clients",
        "https://169.254.169.254/latest/meta-data/",
        "https://10.0.0.5/internal",
        "http://example.com/insecure-http",
    ],
)
def test_validate_external_webhook_url_blocks_ssrf(bad_url):
    """validate_external_webhook_url обязан блокировать HTTP, Docker-имена и приватные/loopback IP."""
    from services.quality_alert_service import validate_external_webhook_url

    with pytest.raises(ValueError):
        validate_external_webhook_url(bad_url)


def test_quality_alert_test_blocks_non_admin_custom_webhook_and_internal_urls():
    """Обычный master не может задать webhook_url (403), а admin не может указать внутренний Docker-URL (400)."""
    master_client, master_headers = _make_client("test", "master", "test", user_id=2)
    res_master = master_client.post(
        "/api/quality/alert/test?webhook_url=https://hooks.example.com/alert",
        headers=master_headers,
    )
    assert res_master.status_code == 403

    admin_client, admin_headers = _make_client("admin", "admin", "gladkaya", user_id=99999)
    res_ssrf = admin_client.post(
        "/api/quality/alert/test?webhook_url=http://whatsapp-bridge:3001/logout",
        headers=admin_headers,
    )
    assert res_ssrf.status_code == 400


def test_send_external_webhook_disables_redirects_and_hides_response_body():
    """send_external_webhook запрещает редиректы и не возвращает тело ответа внешнего/внутреннего сервера."""
    from services.quality_alert_service import send_external_webhook

    fake_resp = MagicMock(status_code=200, text="SECRET_INTERNAL_BODY")
    with (
        patch("services.quality_alert_service.socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]),
        patch("services.quality_alert_service.requests.post", return_value=fake_resp) as mock_post,
    ):
        res = send_external_webhook("https://hooks.example.com/alert", {"event": "test"})

    assert res == {"status": "sent", "status_code": 200}
    assert "response" not in res
    assert mock_post.call_args.kwargs.get("allow_redirects") is False


# ── 4. INTERNAL BRIDGE AUTHENTICATION ────────────────────────────────────────

def test_bridge_auth_headers_sent_by_backend_services(monkeypatch):
    """Сервисы WhatsApp и MAX Personal формируют заголовок X-Bridge-Token при заданном BRIDGE_WEBHOOK_SECRET."""
    from services.max_personal_service import _get_bridge_auth_headers as max_headers
    from services.whatsapp_service import _get_bridge_auth_headers as wa_headers

    monkeypatch.setenv("BRIDGE_WEBHOOK_SECRET", "super-secret-bridge-token")
    assert wa_headers() == {"X-Bridge-Token": "super-secret-bridge-token"}
    assert max_headers() == {"X-Bridge-Token": "super-secret-bridge-token"}

    monkeypatch.delenv("BRIDGE_WEBHOOK_SECRET", raising=False)
    monkeypatch.delenv("X_BRIDGE_TOKEN", raising=False)
    monkeypatch.delenv("BRIDGE_TOKEN", raising=False)
    assert wa_headers() == {}
    assert max_headers() == {}
