import pytest
from datetime import datetime, timedelta
from database import get_store
from api.reactivation import get_reactivated_phones, determine_client_status, normalize_phone


@pytest.fixture
def store():
    return get_store("gladkaya")


def test_reactivation_retention_upcoming_booking(store):
    """Будущая запись на процедуру делает клиента 'Записан' (reactivated)."""
    test_phone = "79991112233"
    tomorrow = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%d")
    
    bid = store.add_booking(
        client_name="Тест Будущая Запись",
        client_phone=test_phone,
        service_name="Косметология",
        booking_date=tomorrow,
        booking_time="14:00",
        status="new"
    )
    
    try:
        active_phones = get_reactivated_phones(store, retention_days=30)
        assert test_phone in active_phones
        
        status = determine_client_status(test_phone, test_phone, active_phones, {}, target_store=store)
        assert status == "reactivated"
    finally:
        store.delete_booking(bid)


def test_reactivation_retention_recent_past_booking(store):
    """Недавний визит (меньше retention_days) сохраняет клиента в статусе 'Записан' (не реактивируем повторно)."""
    test_phone = "79991112244"
    recent_date = (datetime.now() - timedelta(days=10)).strftime("%Y-%m-%d")
    
    bid = store.add_booking(
        client_name="Тест Недавний Визит",
        client_phone=test_phone,
        service_name="Чистка лица",
        booking_date=recent_date,
        booking_time="12:00",
        status="completed"
    )
    
    try:
        active_phones = get_reactivated_phones(store, retention_days=30)
        assert test_phone in active_phones
        
        status = determine_client_status(test_phone, test_phone, active_phones, {}, target_store=store)
        assert status == "reactivated"
    finally:
        store.delete_booking(bid)


def test_reactivation_retention_expired_past_booking_returns_to_sleeping(store):
    """Визит более чем retention_days назад автоматически переводит клиента обратно в 'Спят' (готовит к новой реактивации)."""
    test_phone = "79991112255"
    old_date = (datetime.now() - timedelta(days=46)).strftime("%Y-%m-%d")
    
    bid = store.add_booking(
        client_name="Тест Старый Визит",
        client_phone=test_phone,
        service_name="Пилинг",
        booking_date=old_date,
        booking_time="11:00",
        status="completed"
    )
    
    try:
        active_phones = get_reactivated_phones(store, retention_days=45)
        assert test_phone not in active_phones
        
        status = determine_client_status(test_phone, test_phone, active_phones, {}, target_store=store)
        assert status == "sleeping"
    finally:
        store.delete_booking(bid)


def test_reactivation_retention_cancelled_booking_is_ignored(store):
    """Отмененная запись не делает клиента записанным."""
    test_phone = "79991112266"
    tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    
    bid = store.add_booking(
        client_name="Тест Отмена",
        client_phone=test_phone,
        service_name="Массаж",
        booking_date=tomorrow,
        booking_time="10:00",
        status="cancelled"
    )
    
    try:
        active_phones = get_reactivated_phones(store, retention_days=30)
        assert test_phone not in active_phones
        
        status = determine_client_status(test_phone, test_phone, active_phones, {}, target_store=store)
        assert status == "sleeping"
    finally:
        store.delete_booking(bid)
