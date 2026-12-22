# -*- coding: utf-8 -*-
"""
Regression test for Quality Flywheel:
Issues:
1. "Способ получения неправильно написан" (вместо адреса кабинета выводилось "г лица на завтра на 11 00")
2. "Почему сумма уточняется если она есть в прайсе?" (для Вакуумный RF-лифтинг лица сумма не подтягивалась из каталога)
3. "Услуга отдельной строкой уже написана. В примечании не дублируй название услуги." (в 📝 Примечания дублировалась услуга)
"""

import os
import sys
import pytest
from unittest.mock import patch, MagicMock

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from core.utils import estimate_service_price, is_procedure_or_service
from services.order_service import extract_delivery_info_from_dialog
from services.dialog_engine import _normalize_and_enrich_order
from services.crm_service import LocalCRMConnector
from scripts.init_test_tenant import init_test_tenant


@pytest.fixture(autouse=True)
def setup_test_tenant():
    init_test_tenant()
    yield


def test_is_procedure_and_price_resolution_rf_lifting():
    """Проверяет, что Вакуумный RF-лифтинг лица распознается как процедура и получает точную цену 1600 руб."""
    assert is_procedure_or_service("Вакуумный RF-лифтинг лица", business_type="test") is True
    price = estimate_service_price("Вакуумный RF-лифтинг лица", business_type="test")
    assert price == 1600.0


def test_delivery_regex_does_not_extract_service_and_time():
    """Проверяет, что фраза 'лифтинг лица на завтра на 11 00' не парсится как адрес доставки."""
    messages = [
        {"role": "user", "text": "Здравствуйте, запишите меня на вакуумный rf-лифтинг лица на завтра на 11 00, Анна, 89001312982"}
    ]
    addr = extract_delivery_info_from_dialog(messages, business_type="test")
    assert "г лица" not in addr
    assert "завтра" not in addr
    assert addr == ""


def test_normalize_and_enrich_order_sets_cabinet_and_price():
    """Проверяет, что процедура обогащается салонным адресом кабинета и ценой из прайса."""
    raw_order = {
        "client_name": "Анна",
        "phone": "+7 (900) 131-29-82",
        "service": "Вакуумный RF-лифтинг лица",
        "booking_time": "26 ноября в 11:00",
        "business_type": "test"
    }
    messages = [
        {"role": "user", "text": "Хочу записаться на вакуумный rf-лифтинг лица на завтра на 11 00"}
    ]
    enriched = _normalize_and_enrich_order(raw_order, messages, business_type="test", session_id="test_sess_rf")

    assert enriched["address"].startswith("🏢 Кабинет")
    assert "г лица" not in enriched["address"]
    assert enriched["amount"] == 1600.0


def test_crm_notification_format_no_duplicate_notes_and_exact_price():
    """
    Проверяет карточку Telegram-уведомления:
    1. Адрес — кабинетный (не мусорный 'г лица').
    2. Сумма — точная из прайса (1 600 ₽, а не 'Уточняется').
    3. Товар/Услуга — на отдельной строке.
    4. Примечания — не содержат повтор названия услуги (или отсутствуют, если заметок не было).
    """
    connector = LocalCRMConnector()

    order_data = {
        "client_name": "Анна",
        "phone": "79001312982",
        "service": "Вакуумный RF-лифтинг лица",
        "booking_time": "26 ноября в 11:00",
        "address": "г лица на завтра на 11 00",  # мусорная строка на входе
        "notes": "Услуга: Вакуумный RF-лифтинг лица",  # дублирующее примечание
        "amount": 0.0,  # не указано
    }

    sent_messages = []

    def mock_notify(text, business_type):
        sent_messages.append((text, business_type))
        return ["504826449"]

    with patch("services.telegram_service.notify_admins_telegram", side_effect=mock_notify):
        res = connector.send_lead(order_data, business_type="test", session_id="test_notification_tg", extra_info={"force_notify": True})
        assert res.get("result") == "success"

    assert len(sent_messages) == 1
    msg_text, b_type = sent_messages[0]

    # 1. Товар / Услуга на отдельной строке
    assert "📦 <b>Товар / Услуга:</b> Вакуумный RF-лифтинг лица" in msg_text

    # 2. Сумма из прайса (1 600 ₽), а не "Уточняется"
    assert "💰 <b>Сумма:</b> 1 600 ₽" in msg_text
    assert "Уточняется" not in msg_text

    # 3. Адрес исправлен на кабинет (мусор 'г лица на завтра' отсечен)
    assert "🏢 Кабинет:" in msg_text
    assert "г лица на завтра" not in msg_text

    # 4. В примечаниях нет дублирования услуги
    assert "📝 <b>Примечания:</b> Услуга: Вакуумный RF-лифтинг лица" not in msg_text
    assert "Примечания:" not in msg_text


def test_crm_notification_preserves_real_notes():
    """Проверяет, что реальные примечания клиента сохраняются, но без префикса услуги."""
    connector = LocalCRMConnector()

    order_data = {
        "client_name": "Анна",
        "phone": "79001312982",
        "service": "Вакуумный RF-лифтинг лица",
        "booking_time": "26 ноября в 11:00",
        "descr": "Услуга: Вакуумный RF-лифтинг лица | Чувствительная кожа, аллергия на холод",
        "amount": 1600.0,
    }

    sent_messages = []

    def mock_notify(text, business_type):
        sent_messages.append((text, business_type))
        return ["504826449"]

    with patch("services.telegram_service.notify_admins_telegram", side_effect=mock_notify):
        res = connector.send_lead(order_data, business_type="test", session_id="test_notification_real_notes", extra_info={"force_notify": True})
        assert res.get("result") == "success"

    assert len(sent_messages) == 1
    msg_text, _ = sent_messages[0]

    assert "📦 <b>Товар / Услуга:</b> Вакуумный RF-лифтинг лица" in msg_text
    assert "📝 <b>Примечания:</b> Чувствительная кожа, аллергия на холод" in msg_text
    assert "Услуга: Вакуумный RF-лифтинг лица |" not in msg_text
