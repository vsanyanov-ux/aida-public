# -*- coding: utf-8 -*-
"""
Тесты сервисного слоя реактивации (services/reactivation_service.py).
"""

import pytest
from datetime import datetime, timedelta
from database import get_store
from services.reactivation_service import (
    has_deposit,
    get_client_cosmetic_data,
    generate_personalized_message_salon,
    find_matching_sessions,
    find_target_session,
    get_reactivated_phones,
    determine_client_status,
    get_normalized_session,
    calculate_reactivation_stats,
    start_reactivation_drafts,
    get_client_chat_details,
    set_client_status_service,
    reset_client_status_only_service,
    reset_client_status_and_chat_history,
    clear_client_draft_service,
    clear_all_drafts_service
)


@pytest.fixture
def store():
    return get_store("gladkaya")


def test_has_deposit():
    assert has_deposit("Депозит: 1 500,00 р.") is True
    assert has_deposit("0 р.") is False
    assert has_deposit("0,00 р.") is False
    assert has_deposit("Депозит: 0 р.") is False
    assert has_deposit("500 р.") is True


def test_cosmetic_data_determinism():
    client = {"name": "Елена", "phone": "79001234567"}
    last_cream, suggested_cream, procedure = get_client_cosmetic_data(client)
    assert last_cream is not None and len(last_cream) > 0
    assert suggested_cream is not None and len(suggested_cream) > 0
    assert procedure is not None and len(procedure) > 0

    # Повторный вызов дает те же значения
    l2, s2, p2 = get_client_cosmetic_data(client)
    assert (last_cream, suggested_cream, procedure) == (l2, s2, p2)


def test_generate_personalized_message():
    client = {"name": "Анна Иванова", "phone": "79001112233", "balance": "Депозит: 2 000,00 р."}
    
    # 1. С шаблоном и переменными
    msg = generate_personalized_message_salon(
        client,
        prompt="Привет, {имя}! Твой баланс {баланс}.",
        business_type="gladkaya",
        raw_mode=True
    )
    assert "Привет, Анна!" in msg
    assert "Твой баланс Депозит: 2 000,00 р." in msg

    # 2. Без текста (стандартный шаблон с подвалом)
    msg_default = generate_personalized_message_salon(
        client,
        business_type="test",
        include_footer=True
    )
    assert "Здравствуйте, Анна!" in msg_default
    assert "Кабинет эстетической косметологии (тестовый контур)" in msg_default


def test_calculate_reactivation_stats(store):
    stats = calculate_reactivation_stats("gladkaya", retention_days=45)
    assert "total_clients" in stats
    assert "sleeping" in stats
    assert "active" in stats
    assert "paused" in stats
    assert "reactivated" in stats
    assert "roi" in stats


def test_status_lifecycle_and_resets(store):
    phone = "79998887766"
    
    # 1. Установка статуса 'reactivated'
    set_client_status_service(phone, "reactivated", "gladkaya")
    details = get_client_chat_details(phone, "gladkaya")
    assert details["status"] == "reactivated"

    # 2. Сброс только статуса (reset_status_only)
    reset_client_status_only_service(phone, "gladkaya")
    details2 = get_client_chat_details(phone, "gladkaya")
    assert details2["status"] != "reactivated"

    # 3. Полный сброс (reset_client_status_and_chat_history)
    reset_client_status_and_chat_history(phone, "gladkaya")
    details3 = get_client_chat_details(phone, "gladkaya")
    assert details3["status"] == "sleeping"


def test_lid_and_recent_session_selection():
    phone = "79001312982"
    all_sessions = {
        "maxbot_339891832": [{"role": "assistant", "text": "old maxbot"}],
        "whatsapp_79001312982@c.us": [{"role": "assistant", "text": "campaign"}],
        "whatsapp_75179241779207@lid": [
            {"role": "user", "text": "Привет"},
            {"role": "assistant", "text": "Ответ"}
        ]
    }
    states_cache = {
        "maxbot_339891832": {
            "phone": phone,
            "last_active_time": 1000.0,
            "updated_at": "2026-09-01T10:00:00"
        },
        "whatsapp_79001312982@c.us": {
            "phone": phone,
            "last_active_time": 2000.0,
            "updated_at": "2026-11-01T10:00:00"
        },
        "whatsapp_75179241779207@lid": {
            "phone": phone,
            "real_phone": phone,
            "last_active_time": 3000.0,
            "updated_at": "2026-11-02T14:03:32"
        }
    }
    matching = find_matching_sessions(phone, phone, all_sessions, states_cache=states_cache)
    assert "whatsapp_75179241779207@lid" in matching
    assert "maxbot_339891832" in matching
    assert "whatsapp_79001312982@c.us" in matching

    target = find_target_session(phone, phone, all_sessions, states_cache=states_cache)
    assert target == "whatsapp_75179241779207@lid"
