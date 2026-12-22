# -*- coding: utf-8 -*-
"""
Тест регрессии: предотвращение потери заявки в CRM и отсутствия оповещения в notifier,
когда ИИ пишет текстовое подтверждение («Подтверждаю запись...»), но забывает тег [ORDER_JSON],
особенно в сессиях, где ранее уже были бронирования (включая отмененные).
"""

import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.llm.parsing import extract_verbal_order_json
from database import get_store
from services.dialog.guardrails import (
    is_explicit_booking_confirmation,
    is_hallucinated_booking_confirmation,
)
from services.dialog_engine import process_dialog_turn


SAMPLE_CONFIRMATION_TEXT = """Прекрасный выбор! 🔥

Подтверждаю запись:

**📅 Сегодня, 27 ноября (пятница)**
**⏰ 16:00**
**💎 Желтый (ретиноловый) пилинг — 3 800 ₽ (акция ноября!)**
**📍 Кабинет: Тестовый кабинет косметолога (MAX + Telegram)**

📄 Записываясь, вы даёте согласие на обработку персональных данных: https://aidaplatform.ru/legal/test

Ждём вас в 16:00! Если будут вопросы по подготовке — спрашивайте 🌸"""


def test_is_explicit_booking_confirmation_detection():
    """Проверяет, что паттерны явного подтверждения записи надёжно распознают фразы бота."""
    assert is_explicit_booking_confirmation(SAMPLE_CONFIRMATION_TEXT) is True
    assert is_explicit_booking_confirmation("Подтверждаю запись на 16:00.") is True
    assert is_explicit_booking_confirmation("Подтверждаю вашу запись на желтый пилинг.") is True
    assert is_explicit_booking_confirmation("Записал вас на 16:00.") is True
    assert is_explicit_booking_confirmation("Вы записаны на сегодня в 16:00.") is True
    assert is_explicit_booking_confirmation("Запись подтверждена на 16:00.") is True

    # Обычные вопросы или предложения слотов не должны считаться подтверждением
    assert is_explicit_booking_confirmation("Могу предложить вам 16:00 или 17:00. Какое время вам подходит?") is False
    assert is_explicit_booking_confirmation("А какую процедуру вы хотели бы сделать?") is False
    assert is_explicit_booking_confirmation("Подскажите, на какую дату вас записать?") is False


def test_extract_verbal_order_json_from_confirmation():
    """Проверяет извлечение структурированного заказа из текстового подтверждения при отсутствии тега."""
    order = extract_verbal_order_json(
        SAMPLE_CONFIRMATION_TEXT,
        phone="79001312982",
        client_name="Владимир",
        business_type="test",
    )
    assert order is not None
    assert "желт" in str(order.get("service", "")).lower()
    assert "16:00" in str(order.get("booking_time", ""))
    assert order.get("amount") == 3800.0
    assert order.get("phone") == "79001312982"
    assert order.get("client_name") == "Владимир"


@pytest.mark.asyncio
async def test_multi_turn_booking_with_prior_cancelled_booking_creates_crm_order_and_notifies():
    """
    Эмуляция реального сценария из обращения пользователя:
    1. У клиента в истории сессии уже была запись с [ORDER_JSON], которую он отменил.
    2. Клиент начинает новую запись: «Запиши на сегодня на 15:20» -> «16» -> «желтый».
    3. Модель выдает явное подтверждение «Подтверждаю запись: ... 16:00 ... Желтый пилинг ...» БЕЗ [ORDER_JSON].
    4. Система НЕ должна блокировать гард из-за того, что ранее был [ORDER_JSON]!
    5. Заявка и бронь ОБЯЗАНЫ создаться в CRM, и должно быть вызвано оповещение в Notifier/Telegram.
    """
    store = get_store("test")
    session_id = "test_multi_turn_prior_booking_guard"
    store.clear_session(session_id)
    test_phone = "79001312982"

    try:
        # Имитируем историю сессии с предыдущим бронированием и отменой
        prior_messages = [
            {"role": "user", "text": "Запиши на 14:00 на пилинг"},
            {
                "role": "assistant",
                "text": "Подтверждаю запись на 14:00!\n[ORDER_JSON]\n{\"client_name\": \"Владимир\", \"phone\": \"79001312982\", \"service\": \"Пилинг\", \"booking_time\": \"14:00\"}\n[/ORDER_JSON]",
            },
            {"role": "user", "text": "Отмени мою запись."},
            {
                "role": "assistant",
                "text": "Понял, отменяю запись на 14:00.\n[CANCEL_JSON]\n{\"phone\": \"79001312982\", \"action\": \"cancel\"}\n[/CANCEL_JSON]",
            },
            {"role": "user", "text": "Запиши на сегодня на 15:20."},
            {
                "role": "assistant",
                "text": "Сегодня свободные окна: 16:00, 17:00, 18:00. Могу предложить 16:00. Какое время подходит?",
            },
            {"role": "user", "text": "16"},
            {
                "role": "assistant",
                "text": "Отлично, 16:00 сегодня! А какую процедуру вы хотели бы сделать? Например, желтый пилинг по акции за 3 800 ₽?",
            },
        ]
        store.save_session_messages(session_id, prior_messages)
        store.save_session_state(
            session_id,
            {
                "real_phone": test_phone,
                "phone": test_phone,
                "client_phone": test_phone,
                "client_name": "Владимир",
                "business_type": "test",
            },
        )

        sent_notifications = []

        def fake_notify(text, business_type, reply_markup=None):
            sent_notifications.append((text, business_type))
            return ["mock_admin_123"]

        from datetime import datetime
        fake_now = datetime(2026, 11, 27, 12, 0)
        # Имитируем ответ LLM, который забыл [ORDER_JSON] (как на скриншоте пользователя)
        with patch("services.dialog._compat.get_call_yandex_gpt") as mock_gpt_getter, patch(
            "services.telegram_service.notify_admins_telegram", side_effect=fake_notify
        ), patch("core.utils.get_msk_now", return_value=fake_now), patch(
            "services.dialog.guardrails.get_msk_now", return_value=fake_now
        ), patch(
            "services.dialog.context_builder.get_msk_now", return_value=fake_now
        ):
            # Первый вызов вернет текст без [ORDER_JSON], рефлексия (если вызовется) может вернуть с [ORDER_JSON]
            mock_llm = MagicMock()
            mock_llm.return_value = SAMPLE_CONFIRMATION_TEXT
            mock_gpt_getter.return_value = mock_llm

            # Временно снимаем PYTEST_CURRENT_TEST, чтобы проверить реальный триггер отправки в Notifier/Telegram
            with patch.dict(os.environ, {"PYTEST_CURRENT_TEST": ""}):
                result = await process_dialog_turn(
                    session_id=session_id,
                    user_message="желтый",
                    business_type="test",
                    channel="max_personal",
                    sender_phone=test_phone,
                    chat_id="612583943",
                    client_name="Владимир",
                )

            # Проверяем, что заявка создана и не потеряна!
            assert result.order_created is True, f"Заявка не была создана! reply: {result.reply_text}"
            assert result.order_data, "order_data пустое!"
            srv_lower = str(result.order_data.get("service", "")).lower()
            assert any(w in srv_lower for w in ("желт", "жёлт", "ретинол"))

            # Проверяем, что запись зафиксирована в test.db
            all_bookings = store.get_client_bookings(phone=test_phone)
            active_16 = [
                b for b in all_bookings
                if b.get("booking_time") == "16:00" and b.get("status") in ("new", "confirmed", "подтверждена")
            ]
            assert len(active_16) > 0, f"Запись на 16:00 не появилась в расписании базы! Были: {all_bookings}"

            # Проверяем отправку операционного уведомления мастеру в Notifier
            assert len(sent_notifications) > 0, "Оповещение в Notifier не было отправлено!"
            assert "16:00" in sent_notifications[0][0] or "Заявка" in sent_notifications[0][0]
    finally:
        store.clear_session(session_id)
        with store._get_conn() as conn:
            conn.execute("DELETE FROM bookings WHERE client_phone = ? AND booking_time = '16:00'", (test_phone,))
            conn.execute("DELETE FROM orders WHERE phone = ? AND descr LIKE '%16:00%'", (test_phone,))
            conn.commit()
