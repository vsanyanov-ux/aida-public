from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from core.circuit_breaker import CircuitState
from services import yclients_slots
from services.slots_service import get_local_crm_slots


@pytest.fixture(autouse=True)
def _reset_yclients_state():
    yclients_slots.clear_yclients_slots_cache()
    yclients_slots.yclients_breaker._state = CircuitState.CLOSED
    yclients_slots.yclients_breaker._failure_count = 0
    yield
    yclients_slots.clear_yclients_slots_cache()
    yclients_slots.yclients_breaker._state = CircuitState.CLOSED
    yclients_slots.yclients_breaker._failure_count = 0


def test_fetch_yclients_returns_none_when_disabled():
    with patch.object(yclients_slots, "YCLIENTS_SLOTS_ENABLED", False):
        assert yclients_slots.fetch_yclients_bookable_times("2026-12-14", "gladkaya") is None


def test_fetch_yclients_ignores_other_business_types():
    with (
        patch.object(yclients_slots, "YCLIENTS_SLOTS_ENABLED", True),
        patch.object(yclients_slots, "YCLIENTS_LOCATION_ID", 551243),
        patch.object(yclients_slots, "YCLIENTS_STAFF_ID", 1603881),
        patch.object(yclients_slots, "YCLIENTS_SERVICE_ID", 14541277),
        patch.object(yclients_slots, "YCLIENTS_WIDGET_BEARER", "test-token"),
        patch.object(yclients_slots, "YCLIENTS_BUSINESS_TYPES", ("gladkaya",)),
    ):
        assert yclients_slots.is_yclients_slots_configured("test") is False
        assert yclients_slots.fetch_yclients_bookable_times("2026-12-14", "test") is None


def test_fetch_yclients_parses_and_caches_slots():
    fake_payload = {
        "data": [
            {"attributes": {"time": "16:00", "is_bookable": True}},
            {"attributes": {"time": "10:10", "is_bookable": True}},
            {"attributes": {"time": "09:00", "is_bookable": False}},
            {"attributes": {"time": "10:10", "is_bookable": True}},
        ]
    }
    mock_resp = MagicMock()
    mock_resp.json.return_value = fake_payload
    mock_resp.raise_for_status.return_value = None

    mock_client = MagicMock()
    mock_client.__enter__.return_value = mock_client
    mock_client.post.return_value = mock_resp

    with (
        patch.object(yclients_slots, "YCLIENTS_SLOTS_ENABLED", True),
        patch.object(yclients_slots, "YCLIENTS_LOCATION_ID", 551243),
        patch.object(yclients_slots, "YCLIENTS_STAFF_ID", 1603881),
        patch.object(yclients_slots, "YCLIENTS_SERVICE_ID", 14541277),
        patch.object(yclients_slots, "YCLIENTS_WIDGET_BEARER", "test-token"),
        patch.object(yclients_slots, "YCLIENTS_BUSINESS_TYPES", ("gladkaya",)),
        patch("services.yclients_slots.httpx.Client", return_value=mock_client),
    ):
        slots1 = yclients_slots.fetch_yclients_bookable_times("2026-12-14", "gladkaya")
        slots2 = yclients_slots.fetch_yclients_bookable_times("2026-12-14", "gladkaya")

    assert slots1 == ["10:10", "16:00"]
    assert slots2 == ["10:10", "16:00"]
    assert mock_client.post.call_count == 1


def test_fetch_yclients_fallback_on_network_error():
    mock_client = MagicMock()
    mock_client.__enter__.return_value = mock_client
    mock_client.post.side_effect = RuntimeError("timeout")

    with (
        patch.object(yclients_slots, "YCLIENTS_SLOTS_ENABLED", True),
        patch.object(yclients_slots, "YCLIENTS_LOCATION_ID", 551243),
        patch.object(yclients_slots, "YCLIENTS_STAFF_ID", 1603881),
        patch.object(yclients_slots, "YCLIENTS_SERVICE_ID", 14541277),
        patch.object(yclients_slots, "YCLIENTS_WIDGET_BEARER", "test-token"),
        patch("services.yclients_slots.httpx.Client", return_value=mock_client),
    ):
        assert yclients_slots.fetch_yclients_bookable_times("2026-12-14", "gladkaya") is None


def test_get_local_crm_slots_merges_yclients_and_local_bookings():
    """Слоты YClients (10:10, 11:00, 13:05, 16:00) объединяются с локальной бронью на 11:00."""
    mock_store = MagicMock()
    mock_store.get_all_bookings.return_value = [
        {
            "id": 1,
            "booking_date": "2026-12-14",
            "booking_time": "11:00",
            "client_name": "Анна",
            "service_name": "Комбинированная чистка",
            "duration_min": 60,
            "status": "confirmed",
        }
    ]
    fixed_now = datetime(2026, 12, 13, 12, 0, 0)

    with (
        patch("core.utils.get_msk_now", return_value=fixed_now),
        patch(
            "services.yclients_slots.fetch_yclients_bookable_times",
            return_value=["10:10", "11:00", "13:05", "16:00"],
        ),
    ):
        free_slots, busy_slots, active_bookings = get_local_crm_slots(
            mock_store, "2026-12-14", business_type="gladkaya"
        )

    # 10:10 + 60 мин = 11:10 пересекается с локальной бронью 11:00-12:00 -> тоже исключается!
    assert free_slots == ["13:05", "16:00"]
    assert "09:00" in busy_slots
    assert "11:00" in busy_slots
    assert len(active_bookings) == 1
