# -*- coding: utf-8 -*-
"""
Регрессионные security contract-тесты Фазы 0 (Инцидент):
1. Закрытие открытой регистрации POST /api/auth/register (только X-Admin-API-Key).
2. Обязательная авторизация (401) для /feedback, /few-shot, /quality, /rsi, /models,
   управления WhatsApp и ручных пауз WhatsApp / Telegram.
3. Принудительная изоляция тенанта (non-admin не может читать/мутировать чужой бизнес).
4. Проверка docker-compose.yml: порты только на 127.0.0.1, мосты без ports:, Phoenix с auth.
"""

from pathlib import Path
from unittest.mock import patch
import uuid

import pytest
import yaml
from fastapi.testclient import TestClient

from main import app
from core.db.store import get_store
from core.security import create_session_token


PROJECT_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def anon_client():
    return TestClient(app)


@pytest.fixture
def test_master_client():
    c = TestClient(app)
    token = create_session_token(
        user_id=99,
        username="test",
        role="master",
        business_type="test",
    )
    c.cookies.set("crm_session", token)
    return c


def test_register_requires_admin_api_key(anon_client, monkeypatch):
    monkeypatch.setattr("api.dependencies.ADMIN_API_KEY", "super-secret-admin-key-phase0")

    # 1. Без ключа -> 401
    res_no_key = anon_client.post(
        "/api/auth/register",
        json={"username": "attacker", "password": "pw"},
    )
    assert res_no_key.status_code == 401

    # 2. С неверным ключом -> 401
    res_bad_key = anon_client.post(
        "/api/auth/register",
        headers={"X-Admin-API-Key": "wrong-key"},
        json={"username": "attacker", "password": "pw"},
    )
    assert res_bad_key.status_code == 401

    # 3. С валидным админским ключом в отдельный тенант -> 200
    uname = f"legit_master_{uuid.uuid4().hex[:6]}"
    res_ok = anon_client.post(
        "/api/auth/register",
        headers={"X-Admin-API-Key": "super-secret-admin-key-phase0"},
        json={"username": uname, "password": "strong_password_123", "business_type": "test"},
    )
    assert res_ok.status_code == 200
    assert res_ok.json()["business_type"] == "test"
    assert get_store("test").get_user_by_username(uname) is not None
    assert get_store("gladkaya").get_user_by_username(uname) is None


@pytest.mark.parametrize(
    "method,url,json_body",
    [
        ("GET", "/api/feedback", None),
        ("POST", "/api/feedback", {"session_id": "s1", "user_query": "q", "bot_response": "a"}),
        ("GET", "/api/feedback/session/whatsapp_79001112233@c.us/messages", None),
        ("POST", "/api/feedback/1/promote", None),
        ("DELETE", "/api/feedback/1", None),
        ("GET", "/api/few-shot", None),
        ("POST", "/api/few-shot", {"user_query": "q", "ideal_response": "a"}),
        ("PUT", "/api/few-shot/1", {"ideal_response": "a2"}),
        ("DELETE", "/api/few-shot/1", None),
        ("GET", "/api/quality/trends", None),
        ("POST", "/api/quality/run-evals", None),
        ("GET", "/api/quality/evals-status", None),
        ("POST", "/api/quality/alert/test", None),
        ("POST", "/api/rsi/trigger-cycle", {"business_type": "gladkaya", "dry_run": True}),
        ("GET", "/api/rsi/status", None),
        ("GET", "/api/rsi/history", None),
        ("POST", "/api/rsi/rollback/1", {"business_type": "gladkaya"}),
        ("POST", "/api/rsi/curate-few-shot", {"business_type": "gladkaya"}),
        ("GET", "/api/models/config", None),
        ("POST", "/api/models/config", {"enabled": True}),
        ("POST", "/api/models/playground/compare", {"message": "hi"}),
        ("POST", "/api/models/evals/benchmark", {"model_name": "deepseek-v4-flash"}),
        ("GET", "/whatsapp/qr", None),
        ("GET", "/api/whatsapp/qr", None),
        ("GET", "/api/api/whatsapp/qr-view", None),
        ("GET", "/api/whatsapp/status", None),
        ("POST", "/api/whatsapp/request-code", {"phone": "79001112233"}),
        ("POST", "/api/whatsapp/restart-bridge", {}),
        ("POST", "/api/whatsapp/reset-session", {}),
        ("POST", "/api/whatsapp/logout", {}),
        ("GET", "/api/whatsapp/alerts-settings", None),
        ("POST", "/api/whatsapp/alerts-settings", {"alerts_enabled": False}),
        ("POST", "/api/whatsapp/pause/79001112233", None),
        ("POST", "/api/whatsapp/unpause/79001112233", None),
        ("POST", "/api/telegram/gladkaya/pause/12345", None),
        ("POST", "/api/telegram/gladkaya/unpause/12345", None),
    ],
)
def test_sensitive_endpoints_reject_anonymous(anon_client, method, url, json_body):
    resp = anon_client.request(method, url, json=json_body)
    assert resp.status_code == 401, f"{method} {url} returned {resp.status_code}: {resp.text}"


def test_non_admin_cannot_cross_tenant_or_mutate_models(test_master_client):
    # 1. Мастер 'test' не может менять глобальный конфиг моделей
    res_cfg = test_master_client.post("/api/models/config", json={"enabled": True})
    assert res_cfg.status_code == 403

    # 2. Запрос к /api/feedback/session/... с подменённым ?business_type=gladkaya привязывается к 'test'
    glad_sess = f"whatsapp_79990001122_{uuid.uuid4().hex[:6]}@c.us"
    get_store("gladkaya").save_session_messages(glad_sess, [{"role": "user", "text": "Секрет Гладкой"}])
    res_msg = test_master_client.get(f"/api/feedback/session/{glad_sess}/messages?business_type=gladkaya")
    assert res_msg.status_code == 200
    assert res_msg.json()["business_type"] == "test"
    assert res_msg.json()["messages"] == []

    # 3. Запрос /api/rsi/status?business_type=gladkaya возвращается для 'test'
    res_rsi = test_master_client.get("/api/rsi/status?business_type=gladkaya")
    assert res_rsi.status_code == 200
    assert res_rsi.json()["business_type"] == "test"

    # 4. Пауза WhatsApp с ?business_type=gladkaya не трогает gladkaya.db
    wa_phone = "79991234567"
    with patch("api.whatsapp.notify_admins_telegram", return_value=[]):
        res_pause = test_master_client.post(f"/api/whatsapp/pause/{wa_phone}?business_type=gladkaya")
    assert res_pause.status_code == 200
    assert res_pause.json()["business_type"] == "test"
    assert get_store("gladkaya").get_session_state(f"whatsapp_{wa_phone}@c.us").get("ai_paused") is not True


def test_whatsapp_webhook_remains_accessible_for_bridge(anon_client):
    with patch("services.whatsapp_service.handle_whatsapp_session_status_change") as mock_status:
        res = anon_client.post(
            "/api/whatsapp/test/webhook",
            json={"typeWebhook": "sessionStatusChanged", "status": "READY", "phone": "79000000000"},
        )
        assert res.status_code == 200
        assert res.json()["business_type"] == "test"
        mock_status.assert_called_once()


def test_docker_compose_hardened():
    compose_path = PROJECT_ROOT / "docker-compose.yml"
    data = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    services = data["services"]

    # Мосты не должны публиковать порты наружу
    assert "ports" not in services["whatsapp-bridge"]
    assert "ports" not in services["max-bridge-test"]

    # Web-бэкенд привязан строго к 127.0.0.1 (за Nginx SSL reverse-proxy)
    web_ports = services["web"].get("ports", [])
    assert web_ports, "web must expose ports on 127.0.0.1"
    for p in web_ports:
        assert str(p).startswith("127.0.0.1:"), f"web port '{p}' is not bound to 127.0.0.1"

    # Phoenix Web UI (проксируется через Nginx на 6006 с SSL, внутренний порт 6007 на 127.0.0.1)
    phoenix_ports = services["phoenix"].get("ports", [])
    assert any("6006" in str(p) or "6007" in str(p) for p in phoenix_ports), "phoenix UI port must be accessible"
    for p in phoenix_ports:
        assert str(p).startswith("127.0.0.1:"), f"phoenix port '{p}' must be bound to 127.0.0.1"

    # Uptime Kuma порт 3001 привязан строго к 127.0.0.1 (доступ через SSH-туннель или Nginx SSL)
    uptime_ports = services["uptime-kuma"].get("ports", [])
    assert any("3001:3001" in str(p) for p in uptime_ports), "uptime-kuma UI port 3001 must be accessible"
    for p in uptime_ports:
        assert str(p).startswith("127.0.0.1:"), f"uptime-kuma port '{p}' must be bound to 127.0.0.1"

    # В Phoenix включена аутентификация
    phoenix_env = services["phoenix"]["environment"]
    assert "PHOENIX_ENABLE_AUTH=true" in phoenix_env
    assert any(str(e).startswith("PHOENIX_SECRET=") for e in phoenix_env)


def test_no_public_pii_exports_in_static():
    """152-ФЗ: в публичной папке static/ не должно быть выгрузок контактов и БД (*.vcf, *.csv, *.xlsx, *.xls, *.db)."""
    static_dir = PROJECT_ROOT / "static"
    forbidden = []
    for pattern in ("*.vcf", "*.csv", "*.xlsx", "*.xls", "*.db"):
        forbidden.extend(str(p.relative_to(PROJECT_ROOT)) for p in static_dir.rglob(pattern))
    assert not forbidden, f"Found public client exports/DB files in static/: {forbidden}"
