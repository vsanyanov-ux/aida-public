# -*- coding: utf-8 -*-
"""
Omnichannel Message Formatting Tests.
Verifies that:
1. MAX receives valid HTML (<b>12:00</b>, <b>Жёлтый пилинг</b>) without raw markdown asterisks.
2. Telegram receives valid HTML (<b>12:00</b>).
3. WhatsApp receives native single-asterisk formatting (*12:00*).
4. No messenger shows broken markdown asterisks (**) or raw service symbols to clients.
"""

import os
import sys
import pytest
from unittest.mock import patch, MagicMock

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from core.formatting import markdown_to_html, markdown_to_whatsapp, strip_all_formatting
from services.maxbot_service import send_maxbot_message
from services.whatsapp_service import convert_markdown_to_whatsapp


def test_max_and_telegram_html_formatting():
    """Проверяет, что для MAX и Telegram Markdown преобразуется в валидный HTML без звездочек."""
    raw = (
        "Спасибо, Анна! Подтверждаю запись:\n\n"
        "📅 Сегодня, 23 ноября (понедельник):\n"
        "⏰ **12:00**\n"
        "💆 **Жёлтый (ретиноловый) пилинг — 3 800 ₽**:\n\n"
        "Ждём вас!"
    )

    html = markdown_to_html(raw)

    assert "<b>12:00</b>" in html
    assert "<b>Жёлтый (ретиноловый) пилинг — 3 800 ₽</b>" in html
    assert "**" not in html, "В HTML-сообщении для MAX/Telegram не должно быть двойных звездочек"


def test_whatsapp_native_formatting():
    """Проверяет, что для WhatsApp двойные звездочки превращаются в одинарные (*bold*)."""
    raw = (
        "Спасибо, Анна! Подтверждаю запись:\n\n"
        "📅 Сегодня, 23 ноября (понедельник):\n"
        "⏰ **12:00**\n"
        "💆 **Жёлтый (ретиноловый) пилинг — 3 800 ₽**:\n\n"
        "Ждём вас!"
    )

    wa_text = convert_markdown_to_whatsapp(raw)

    assert "*12:00*" in wa_text
    assert "*Жёлтый (ретиноловый) пилинг — 3 800 ₽*" in wa_text
    assert "**" not in wa_text, "В сообщении для WhatsApp не должно быть двойных звездочек"
    assert "<b>" not in wa_text, "В сообщении для WhatsApp не должно быть HTML-тегов"


def test_strip_all_formatting():
    """Проверяет полное удаление разметки для fallback режима."""
    raw = "⏰ **12:00** <b>текст</b> `код` *курсив*"
    clean = strip_all_formatting(raw)
    assert clean == "⏰ 12:00 текст код курсив"
    assert "*" not in clean
    assert "<" not in clean


def test_maxbot_gateway_sends_html_without_asterisks():
    """Проверяет, что шлюз send_maxbot_message передает в payload HTML-теги вместо Markdown-звездочек."""
    captured_payloads = []

    def mock_post(url, json=None, headers=None, timeout=None):
        captured_payloads.append(json)
        resp = MagicMock()
        resp.status_code = 200
        resp.text = '{"status": "ok"}'
        return resp

    raw = "Подтверждаю запись на ⏰ **12:00** на процедуру **Пилинг**!"

    with patch("services.maxbot_service.get_maxbot_token", return_value="valid_mock_token_12345"), \
         patch("services.maxbot_service.is_test_environment", return_value=False), \
         patch("requests.post", side_effect=mock_post):
        res = send_maxbot_message(chat_id="13649703", text=raw, business_type="test")

    assert res.get("status") == "sent"
    assert captured_payloads, "Запрос к MAX Bot API должен быть выполнен"

    payload = captured_payloads[0]
    assert payload["format"] == "html"
    assert "<b>12:00</b>" in payload["text"]
    assert "<b>Пилинг</b>" in payload["text"]
    assert "**" not in payload["text"]
