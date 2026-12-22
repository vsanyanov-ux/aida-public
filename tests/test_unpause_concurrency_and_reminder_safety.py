# -*- coding: utf-8 -*-
"""
tests/test_unpause_concurrency_and_reminder_safety.py — Тесты защиты от:
1. Дублирования снятия с паузы (race condition / concurrent unpause).
2. Ошибочного восприятия автонапоминания о визите как сообщения живого мастера.
3. Ложной паузы ИИ при отправке автонапоминаний в MAX Personal и WhatsApp.
4. Ответа на устаревшее приветствие (TTL старых реплик).
"""

import asyncio
import time
import pytest
from unittest.mock import AsyncMock, patch

from core.handover_utils import (
    extract_last_operator_message,
    extract_unanswered_user_messages,
    is_automated_system_or_reminder_msg,
    is_stale_simple_greeting,
)
from services.channel_pause_service import dispatch_channel_unpause


def test_is_automated_system_or_reminder_msg_detects_reminders():
    # Напоминание за 2 часа
    msg_2h = {
        "role": "assistant",
        "text": (
            "Здравствуйте, Анна! 👋\n\n"
            "Ждём вас сегодня в «Тестовый кабинет косметолога (MAX + Telegram)» через 2 часа:\n"
            "⏰ Время: 10:00\n"
            "💆 Услуга: Желтый (ретиноловый) пилинг\n"
            "📍 Адрес: Тестовый кабинет косметолога\n\n"
            "Если у вас возникнут сложности с поиском входа или вы задерживаетесь, пожалуйста, напишите нам! До скорой встречи! ❤️"
        ),
    }
    assert is_automated_system_or_reminder_msg(msg_2h) is True

    # Напоминание за 24 часа
    msg_24h = {
        "role": "assistant",
        "text": "Здравствуйте, Татьяна! Напоминаем, что вы записаны на процедуру чистка лица завтра в 12:00.",
    }
    assert is_automated_system_or_reminder_msg(msg_24h) is True

    # Ноушоу заботливое сообщение
    msg_noshow = {
        "role": "assistant",
        "text": "Здравствуйте, Анна! Мы ждали вас сегодня на процедуру. Подскажите, удалось ли вам дойти?",
    }
    assert is_automated_system_or_reminder_msg(msg_noshow) is True

    # Обычное сообщение живого мастера
    msg_operator = {
        "role": "assistant",
        "text": "Здравствуйте! Да, приходите к 15:00, я вас встречу.",
    }
    assert is_automated_system_or_reminder_msg(msg_operator) is False


def test_extract_last_operator_message_ignores_automated_reminders():
    # История диалога: клиент написал "Привет!", затем робот прислал утреннее напоминание
    history = [
        {"role": "user", "text": "Привет!"},
        {
            "role": "assistant",
            "text": (
                "Здравствуйте, Анна! 👋\n\n"
                "Ждём вас сегодня в «Тестовый кабинет косметолога» через 2 часа:\n"
                "⏰ Время: 10:00\n"
                "💆 Услуга: Желтый (ретиноловый) пилинг\n"
                "До скорой встречи! ❤️"
            ),
        },
    ]
    # Напоминание НЕ должно извлекаться как сообщение живого мастера!
    assert extract_last_operator_message(history) is None


def test_extract_last_operator_message_extracts_real_operator_message():
    history = [
        {"role": "user", "text": "Подскажите, можно перенести запись?"},
        {"role": "assistant", "text": "Да, конечно. Могу предложить завтра в 14:00 или 16:30."},
    ]
    # Сообщение живого мастера извлекается корректно
    assert extract_last_operator_message(history) == "Да, конечно. Могу предложить завтра в 14:00 или 16:30."


def test_is_stale_simple_greeting():
    now = time.time()
    # Приветствие 5 часов назад -> устарело
    assert is_stale_simple_greeting("Привет!", now - 5 * 3600) is True
    assert is_stale_simple_greeting("Здравствуйте", now - 4.5 * 3600) is True

    # Свежее приветствие (10 минут назад) -> НЕ устарело
    assert is_stale_simple_greeting("Привет!", now - 600) is False

    # Содержательный вопрос 5 часов назад -> НЕ простое приветствие, не отсекается
    assert is_stale_simple_greeting("Сколько стоит чистка лица?", now - 5 * 3600) is False


@pytest.mark.asyncio
async def test_dispatch_channel_unpause_prevents_duplicate_calls():
    # Мокаем trigger_max_personal_reply
    with patch("api.max_personal.trigger_max_personal_reply", new_callable=AsyncMock) as mock_trigger:
        with patch("services.channel_pause_service.unpause_session_and_notify", return_value={"client_name": "Анна"}):
            mock_trigger.return_value = {"status": "ok"}

            cb_data = "unpause_maxp_test_dedup_123"

            # Запускаем два параллельных снятия с паузы с одним callback_data
            res1, res2 = await asyncio.gather(
                dispatch_channel_unpause(cb_data, business_type="test"),
                dispatch_channel_unpause(cb_data, business_type="test"),
            )

            assert res1[0] is True
            assert res2[0] is True
            # Триггер автоответа должен быть вызван СТРОГО 1 раз, предотвращая задвоение ответов
            assert mock_trigger.call_count == 1
