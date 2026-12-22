import pytest
from datetime import datetime, timedelta
from database import get_store
from core.tools import execute_tool_call


def test_execute_tool_call_tenant_isolation():
    """
    Проверяет, что execute_tool_call сохраняет запись строго в базу данных целевого тенанта (test),
    а не перенаправляет её в gladkaya.db из-за дефолтных значений в Pydantic схемах.
    """
    test_store = get_store("test")
    glad_store = get_store("gladkaya")

    # Уникальный телефон для изолированного теста
    unique_phone = "79998887711"

    # Очищаем тестового клиента перед запуском
    with test_store.db.connect() as conn:
        conn.execute("DELETE FROM bookings WHERE client_phone = ?", (unique_phone,))
        conn.execute("DELETE FROM clients WHERE phone = ?", (unique_phone,))
        conn.execute("DELETE FROM orders WHERE phone = ?", (unique_phone,))
        conn.commit()

    with glad_store.db.connect() as conn:
        conn.execute("DELETE FROM bookings WHERE client_phone = ?", (unique_phone,))
        conn.execute("DELETE FROM clients WHERE phone = ?", (unique_phone,))
        conn.execute("DELETE FROM orders WHERE phone = ?", (unique_phone,))
        conn.commit()

    booking_date = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%d")
    
    # 1. Вызов бронирования без указания business_type внутри payload (как это делает LLM)
    order_payload = {
        "client_name": "Тестовый Клиент Тенанта",
        "phone": unique_phone,
        "booking_time": f"{booking_date} в 14:00",
        "service": "Желтый (ретиноловый) пилинг",
        "descr": "Тестовая запись для проверки мультитенантности"
    }

    res = execute_tool_call(
        tool_name="book_cabinet_appointment",
        tool_args=order_payload,
        session_id="test_tenant_sess_001",
        business_type="test"
    )

    assert res.get("status") == "success" or res.get("result") == "success", f"Ошибка создания брони: {res}"

    # 2. Проверяем, что запись появилась в test.db
    test_bookings = test_store.get_all_bookings()
    matching_test_bookings = [b for b in test_bookings if b.get("client_phone") == unique_phone]
    assert len(matching_test_bookings) == 1, "Запись не найдена в test.db!"
    assert matching_test_bookings[0]["client_name"] == "Тестовый Клиент Тенанта"
    assert matching_test_bookings[0]["service_name"] == "Желтый (ретиноловый) пилинг"

    # 3. Проверяем, что запись НЕ попала в gladkaya.db (жесткая изоляция данных)
    glad_bookings = glad_store.get_all_bookings()
    matching_glad_bookings = [b for b in glad_bookings if b.get("client_phone") == unique_phone]
    assert len(matching_glad_bookings) == 0, "Утечка данных! Запись тенанта 'test' ошибочно сохранилась в gladkaya.db!"

    # 4. Проверяем отмену записи через tool_cancel_appointment
    cancel_payload = {
        "client_name": "Тестовый Клиент Тенанта",
        "phone": unique_phone,
        "booking_time": f"{booking_date} в 14:00",
        "reason": "Тестовая отмена"
    }
    cancel_res = execute_tool_call(
        tool_name="cancel_appointment",
        tool_args=cancel_payload,
        session_id="test_tenant_sess_001",
        business_type="test"
    )
    assert cancel_res.get("status") == "success" or cancel_res.get("result") == "success"

    # Проверяем, что запись отменилась именно в test.db
    updated_test_bookings = test_store.get_all_bookings()
    cancelled_b = [b for b in updated_test_bookings if b.get("client_phone") == unique_phone]
    assert len(cancelled_b) == 1
    assert cancelled_b[0]["status"] == "cancelled"

    # Cleanup
    with test_store.db.connect() as conn:
        conn.execute("DELETE FROM bookings WHERE client_phone = ?", (unique_phone,))
        conn.execute("DELETE FROM clients WHERE phone = ?", (unique_phone,))
        conn.execute("DELETE FROM orders WHERE phone = ?", (unique_phone,))
        conn.commit()
