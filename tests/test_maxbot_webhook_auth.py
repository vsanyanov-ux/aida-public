# -*- coding: utf-8 -*-
"""
tests/test_maxbot_webhook_auth.py — Регрессионный тест авторизации вебхука MaxBot в production.

Проверяет:
1. В production-окружении при незаданном MAXBOT_WEBHOOK_SECRET запросы отклоняются с 503 (fail-closed).
2. При заданном MAXBOT_WEBHOOK_SECRET вебхук требует корректный заголовок X-Max-Bot-Api-Secret (или query token).
"""

import pytest
from unittest.mock import patch, AsyncMock
from starlette.testclient import TestClient
import main


@pytest.fixture
def test_client():
    return TestClient(main.app)


def test_maxbot_webhook_fail_closed_in_production_without_secret(test_client, monkeypatch):
    """В production без MAXBOT_WEBHOOK_SECRET вебхуки обязаны падать с 503 (fail-closed)."""
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("MAXBOT_WEBHOOK_SECRET", raising=False)

    assert test_client.post("/api/maxbot/test/webhook", json={}).status_code == 503
    assert test_client.post("/api/maxbot/notify/webhook", json={}).status_code == 503


def test_maxbot_webhook_enforces_secret_when_configured(test_client, monkeypatch):
    """При заданном MAXBOT_WEBHOOK_SECRET проверка строго соблюдается."""
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("MAXBOT_WEBHOOK_SECRET", "super_secret_token_123")

    fake_turn = AsyncMock()
    fake_turn.is_handover = False
    fake_turn.status = "ok"
    fake_turn.reply_text = "Тестовый ответ"

    payload = {
        "update_type": "message_created",
        "message": {
            "sender": {"user_id": 12345, "first_name": "Test"},
            "recipient": {"chat_type": "dialog"},
            "body": {"mid": "mid-1", "text": "Привет"},
        },
    }

    # Без заголовка -> 401
    res_no = test_client.post("/api/maxbot/test/webhook", json=payload)
    assert res_no.status_code == 401

    # С неверным заголовком -> 401
    res_bad = test_client.post(
        "/api/maxbot/test/webhook",
        headers={"X-Max-Bot-Api-Secret": "wrong_secret"},
        json=payload,
    )
    assert res_bad.status_code == 401

    # С корректным заголовком -> 200
    with patch("api.maxbot.process_dialog_turn", new=AsyncMock(return_value=fake_turn)), \
         patch("api.maxbot.send_maxbot_message", return_value={"status": "sent"}):
        res_ok = test_client.post(
            "/api/maxbot/test/webhook",
            headers={"X-Max-Bot-Api-Secret": "super_secret_token_123"},
            json=payload,
        )
        assert res_ok.status_code == 200
