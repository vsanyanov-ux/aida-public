import pytest
from database import store, get_store
from core.utils import estimate_service_price
from core.tools import execute_tool_call

def test_estimate_service_price():
    """Тестирование автоматической оценки стоимости услуг по названию."""
    assert estimate_service_price("Личная консультация") == 2000.0
    assert estimate_service_price("Консультация косметолога") == 2000.0
    assert estimate_service_price("Подбор ухода за лицом") == 2000.0
    assert estimate_service_price("Диагностика кожи") == 2000.0
    assert estimate_service_price("Разбор косметички") == 2000.0
    assert estimate_service_price("Пилинг BioRePeel") in (3500.0, 4000.0)
    assert estimate_service_price("Желтый (ретиноевый) пилинг") == 4500.0
    assert estimate_service_price("Жёлтый (ретиноловый) пилинг") == 4500.0
    assert estimate_service_price("Карбокситерапия") == 3500.0
    assert estimate_service_price("Комбинированная чистка") == 3000.0
    assert estimate_service_price("Стрижка и укладка") == 1800.0
    assert estimate_service_price("Пробный урок") == 0.0

def test_booking_auto_amount_and_roi_sync():
    """Проверка автоматической подстановки 2000 руб. в запись и учет в ROI."""
    from datetime import timedelta
    from core.utils import get_msk_now

    target_store = get_store("gladkaya")
    future_dt = get_msk_now() + timedelta(days=3)
    # Если выпало на воскресенье — сдвигаем на понедельник
    if future_dt.weekday() == 6:
        future_dt += timedelta(days=1)
    future_date_str = future_dt.strftime("%Y-%m-%d")
    future_month_str = future_dt.strftime("%Y-%m")
    
    test_phone = "+79998887766"
    # Очищаем предыдущие тестовые записи
    with target_store._get_conn() as conn:
        conn.execute("DELETE FROM bookings WHERE client_phone LIKE '%9998887766%'")
        conn.execute("DELETE FROM orders WHERE phone LIKE '%9998887766%'")
        conn.commit()

    try:
        # 1. Создаем заказ через execute_tool_call на консультацию (динамическая будущая дата)
        booking_payload = {
            "client_name": "Тестовая Клиентка",
            "phone": test_phone,
            "service": "Личная консультация",
            "booking_time": f"{future_date_str} в 16:45",
            "address": "г. Волгодонск, пр. Строителей, 8",
            "business_type": "gladkaya"
        }
        
        res = execute_tool_call("book_cabinet_appointment", booking_payload, session_id="test_consultation_amount", business_type="gladkaya")
        assert res.get("result") == "success" or res.get("status") == "success"
        
        # 2. Проверяем, что в bookings сумма автоматически выставилась 2000.0
        all_bookings = target_store.get_all_bookings()
        matched = [b for b in all_bookings if "9998887766" in b.get("client_phone", "")]
        assert len(matched) > 0
        booking = matched[0]
        assert booking["amount"] == 2000.0
        assert "консультация" in booking["service_name"].lower()
        
        # 3. Переводим статус в completed (проведена)
        update_res = target_store.update_booking_status(booking["id"], "completed")
        assert update_res is True
        
        # 4. Проверяем аналитику ROI
        roi_data = target_store.get_roi_analytics(month=future_month_str)
        assert roi_data["completed_bookings_count"] > 0
        assert roi_data["gross_revenue"] >= 2000.0
        
        # 5. Проверяем ручную корректировку суммы (например, допродажа до 2500 руб.)
        amount_res = target_store.update_booking_amount(booking["id"], 2500.0)
        assert amount_res is True
        
        updated_roi = target_store.get_roi_analytics(month=future_month_str)
        assert updated_roi["gross_revenue"] >= 2500.0
    finally:
        with target_store._get_conn() as conn:
            conn.execute("DELETE FROM bookings WHERE client_phone LIKE '%9998887766%'")
            conn.execute("DELETE FROM orders WHERE phone LIKE '%9998887766%'")
            conn.commit()
