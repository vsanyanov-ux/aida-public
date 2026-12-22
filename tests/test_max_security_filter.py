# -*- coding: utf-8 -*-
"""
Tests for MAX system security message filtering.
Verifies that system notifications ('Новый вход', security bots 609960315, 14158716)
are ignored and never passed to the LLM or trigger responses.
"""

import pytest
from api.max_personal import is_max_service_or_security_message, max_personal_webhook_inner


def test_is_max_service_or_security_message_by_chat_id():
    assert is_max_service_or_security_message("609960315", "Любой текст") is True
    assert is_max_service_or_security_message("14158716", "Any text") is True
    assert is_max_service_or_security_message("888611697", "Любой текст") is True
    assert is_max_service_or_security_message("612583943", "Привет") is False


def test_is_max_service_or_security_message_by_text():
    security_text = (
        "Новый вход\n\nОбнаружили вход в профиль с вашим номером телефона 26 ноября 2026 07:57 МСК\n\n"
        "Если это были не вы, перейдите в настройки → Устройства → Выйти на всех устройствах"
    )
    assert is_max_service_or_security_message("99999999", security_text) is True
    assert is_max_service_or_security_message("99999999", "New sign-in detected using your phone number") is True
    assert is_max_service_or_security_message("99999999", "Вы написали в поддержку MAX для Бизнеса.") is True
    assert is_max_service_or_security_message("99999999", "Здравствуйте, сколько стоит чистка?") is False


def test_is_max_service_or_security_message_by_sender_name():
    assert is_max_service_or_security_message("99999999", "Привет", sender_name="Поддержка MAX для бизнеса") is True
    assert is_max_service_or_security_message("99999999", "Привет", sender_name="Безопасность") is True
    assert is_max_service_or_security_message("99999999", "Привет", sender_name="Иван") is False


@pytest.mark.asyncio
async def test_max_personal_webhook_ignores_security():
    update = {
        "chatId": "609960315",
        "senderData": {
            "chatId": "609960315",
            "senderName": "Безопасность"
        },
        "messageData": {
            "typeMessage": "textMessage",
            "textMessageData": {
                "textMessage": "Новый вход в профиль"
            }
        }
    }
    res = await max_personal_webhook_inner(update, business_type="test")
    assert res.get("status") == "ignored"
    assert res.get("reason") == "security_notification"
