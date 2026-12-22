import pytest
from core.db.repositories.bookings import BookingsRepository
from database import test_store

def test_booking_source_attribution():
    repo = test_store.bookings
    ai_id = None
    manual_id = None

    try:
        # 1. Add AI Assistant booking (synthetic test data, no real PII)
        ai_id = repo.add_booking(
            client_name="Тест Клиент А",
            client_phone="79990001122",
            service_name="Желтый пилинг",
            booking_date="2026-11-25",
            booking_time="17:30",
            source="ai_assistant",
        )

        # 2. Add Manual booking
        manual_id = repo.add_booking(
            client_name="Тест Клиент Б",
            client_phone="79990003344",
            service_name="мезотерапия",
            booking_date="2026-11-28",
            booking_time="10:00",
            source="manual",
        )

        ai_booking = repo.get_booking_by_id(ai_id)
        manual_booking = repo.get_booking_by_id(manual_id)

        assert ai_booking is not None
        assert ai_booking["source"] == "ai_assistant"

        assert manual_booking is not None
        assert manual_booking["source"] == "manual"

        # 3. Test updating source
        repo.update_booking(manual_id, source="ai_assistant")
        updated = repo.get_booking_by_id(manual_id)
        assert updated["source"] == "ai_assistant"

        repo.update_booking(manual_id, source="manual")
        restored = repo.get_booking_by_id(manual_id)
        assert restored["source"] == "manual"
    finally:
        if ai_id is not None:
            repo.delete_booking(ai_id)
        if manual_id is not None:
            repo.delete_booking(manual_id)
