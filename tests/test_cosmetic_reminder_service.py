import pytest
from datetime import datetime, timedelta
from unittest.mock import patch, MagicMock
from services.cosmetic_reminder_service import (
    get_personalized_cosmetic_reminder_text,
    _is_pure_service,
    check_and_send_cosmetic_reminders,
)
from database import SQLiteStore
from core.db.base import DatabaseConnection


def test_is_pure_service():
    assert _is_pure_service("Чистка лица") is True
    assert _is_pure_service("Комбинированная чистка лица") is True
    assert _is_pure_service("Консультация и подбор крема") is True
    assert _is_pure_service("Подбор домашнего ухода") is True
    assert _is_pure_service("Крем для лица Sesderma") is False
    assert _is_pure_service("Чистка лица + Товар: Sesderma крем") is False
    assert _is_pure_service("Шампунь Virgin Hair") is False
    assert _is_pure_service("AIVA Sensitive сыворотка") is False


def test_get_personalized_cosmetic_reminder_text():
    # Single cream
    text1 = get_personalized_cosmetic_reminder_text("Владимир", "Sesderma Hidraderm крем", "cream")
    assert "Владимир" in text1
    assert "Sesderma Hidraderm крем" in text1
    assert "Баночка, скорее всего, уже подходит к концу" in text1

    # Multiple items combined
    text2 = get_personalized_cosmetic_reminder_text(
        "Владимир",
        ["Sesderma Hidraderm крем", "AIVA Sensitive сыворотка"],
        "cream"
    )
    assert "Владимир" in text2
    assert "Sesderma Hidraderm крем, AIVA Sensitive сыворотка" in text2
    assert "Средства, скорее всего, уже подходят к концу" in text2

    # Hair care
    text3 = get_personalized_cosmetic_reminder_text("Анна", "Шампунь «Легкость жизни»", "hair")
    assert "Анна" in text3
    assert "Флакончик, скорее всего, уже подходит к концу" in text3


def test_quiet_hours_blocks_sending():
    # Simulate 03:43 MSK (outside 11:00-19:00)
    fake_now = datetime(2026, 10, 15, 3, 43, 0)
    with patch("services.cosmetic_reminder_service.get_msk_now", return_value=fake_now):
        sent = check_and_send_cosmetic_reminders()
        assert sent == 0


def test_cooldown_and_grouping(tmp_path):
    test_db = str(tmp_path / "test_cosmetics.db")
    test_store = SQLiteStore(test_db)

    # Add 2 items for Vladimir with same reminder date
    phone = "79001312982"
    id1 = test_store.add_cosmetic_purchase(
        client_name="Владимир",
        client_phone=phone,
        product_name="Sesderma Hidraderm крем",
        product_type="cream",
        purchase_date="2026-08-01",
        lifecycle_days=45
    )
    # Different product
    id2 = test_store.add_cosmetic_purchase(
        client_name="Владимир",
        client_phone=phone,
        product_name="AIVA сыворотка",
        product_type="cream",
        purchase_date="2026-08-01",
        lifecycle_days=45
    )

    fake_now = datetime(2026, 10, 15, 14, 0, 0) # 14:00 MSK (inside 11:00-19:00)
    with patch("services.cosmetic_reminder_service.store", test_store), \
         patch("services.cosmetic_reminder_service.get_msk_now", return_value=fake_now), \
         patch("services.cosmetic_reminder_service.send_whatsapp_message") as mock_wa:
        
        sent = check_and_send_cosmetic_reminders(target_date="2026-10-15")
        assert sent == 1 # Sent 1 combined message, NOT 2 separate messages!
        assert mock_wa.call_count == 1
        call_text = mock_wa.call_args[0][1]
        assert "Sesderma Hidraderm крем" in call_text
        assert "AIVA сыворотка" in call_text

        # Second run immediately: should NOT send again due to 30-day cooldown!
        sent_second = check_and_send_cosmetic_reminders(target_date="2026-10-15")
        assert sent_second == 0
        assert mock_wa.call_count == 1
