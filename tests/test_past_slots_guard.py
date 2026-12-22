import pytest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from core.utils import validate_booking_date_range, detect_past_or_invalid_date_in_text, get_msk_now
from services.slots_service import get_local_crm_slots, get_busy_and_free_slots
from services.chat_service import check_booking_slot_availability


def test_get_local_crm_slots_filters_past_time():
    """Тест: get_local_crm_slots не возвращает слоты, которые уже прошли сегодня."""
    mock_store = MagicMock()
    mock_store.get_all_bookings.return_value = []
    
    # Симулируем текущее время 15:30 МСК
    fixed_now = datetime(2026, 11, 10, 15, 30, 0)
    with patch("core.utils.get_msk_now", return_value=fixed_now):
        today_str = "2026-11-10"
        free_slots, busy_slots, _ = get_local_crm_slots(mock_store, today_str)
        
        # 09:00, 10:00, 11:00, 12:00, 13:00, 14:00, 15:00 должны быть отфильтрованы!
        assert "11:00" not in free_slots
        assert "09:00" not in free_slots
        assert "15:00" not in free_slots
        
        # С учетом 30 мин буфера (15:30 + 30 мин = 16:00), доступны только 16:00 и далее
        for s in free_slots:
            assert s >= "16:00"


def test_get_local_crm_slots_past_date():
    """Тест: для прошедшей даты список свободных слотов всегда пуст."""
    mock_store = MagicMock()
    mock_store.get_all_bookings.return_value = []
    
    fixed_now = datetime(2026, 11, 10, 15, 30, 0)
    with patch("core.utils.get_msk_now", return_value=fixed_now):
        past_str = "2026-11-09"
        free_slots, busy_slots, _ = get_local_crm_slots(mock_store, past_str)
        assert free_slots == []


def test_validate_booking_date_range_rejects_past_time_today():
    """Тест: validate_booking_date_range бракует бронь на прошедшее время сегодня."""
    fixed_now = datetime(2026, 11, 10, 15, 30, 0)
    with patch("core.utils.get_msk_now", return_value=fixed_now):
        # 11:00 сегодня при текущем времени 15:30
        is_valid, err_msg, _ = validate_booking_date_range("2026-11-10 11:00", business_type="gladkaya")
        assert is_valid is False
        assert "уже прошло" in err_msg

        # 18:00 сегодня - валидно
        is_valid_fut, _, _ = validate_booking_date_range("2026-11-10 18:00", business_type="gladkaya")
        assert is_valid_fut is True


def test_detect_past_or_invalid_date_in_text_today_past_time():
    """Тест: текст 'сегодня на 11' или 'на сегодня на 11:00' детектируется как past при времени 15:30."""
    fixed_now = datetime(2026, 11, 10, 15, 30, 0)
    with patch("core.utils.get_msk_now", return_value=fixed_now):
        is_invalid, reason, matched = detect_past_or_invalid_date_in_text("запиши на сегодня на 11")
        assert is_invalid is True
        assert reason == "past"
        assert "11:00" in matched


def test_check_booking_slot_availability_blocks_past_slot():
    """Тест: check_booking_slot_availability отклоняет запись на 11:00 в 15:30."""
    fixed_now = datetime(2026, 11, 10, 15, 30, 0)
    with patch("core.utils.get_msk_now", return_value=fixed_now):
        order_data = {
            "client_name": "Марина Чиркова",
            "phone": "+79001234567",
            "service": "Желтый пилинг",
            "booking_time": "10 ноября, 11:00"
        }
        is_free, feedback = check_booking_slot_availability("test_session_marina", order_data, "gladkaya")
        assert is_free is False
        assert "УЖЕ ПРОШЛО" in feedback
