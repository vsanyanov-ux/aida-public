"""
Регрессия бага «вторая запись стирает первую».

Кейс из жизни: клиентка была записана на 28 ноября (пилинг), затем записалась
на 15 декабря на другую процедуру — и запись на 28 ноября «исчезла» из CRM.

Причина: OrdersRepository._sync_order_to_booking() при отсутствии брони на ту же
дату брал ЛЮБУЮ активную бронь клиента по телефону и перезаписывал её новые
датой/временем/услугой. Вторая независимая запись уничтожала первую.

Правило после фикса:
- та же дата            -> уточнение существующей записи (дедупликация);
- та же услуга          -> перенос записи;
- явный маркер переноса -> перенос записи;
- иначе                 -> НОВАЯ запись, старая остаётся в расписании.
"""
from datetime import datetime, timedelta

import pytest

from database import get_store


def _iso(days_ahead: int) -> str:
    return (datetime.now() + timedelta(days=days_ahead)).strftime("%Y-%m-%d")


def _cleanup(store, phone: str) -> None:
    with store._get_conn() as conn:
        conn.execute("DELETE FROM bookings WHERE client_phone LIKE ?", (f"%{phone[-10:]}%",))
        conn.execute("DELETE FROM orders WHERE phone LIKE ?", (f"%{phone[-10:]}%",))
        conn.commit()


def _booking_payload(phone: str, name: str, service: str, date_iso: str, time_str: str, descr: str = "") -> dict:
    return {
        "client_name": name,
        "phone": phone,
        "service": service,
        "booking_time": f"{date_iso} в {time_str}",
        "address": "🏢 Кабинет: Тестовый кабинет",
        "descr": descr or f"Услуга: {service}",
        "status": "new",
        "business_type": "test",
    }


@pytest.fixture()
def store():
    return get_store("test")


def test_second_booking_on_other_date_does_not_overwrite_first(store):
    """Две разные процедуры на разные даты = две независимые записи."""
    phone = "79001110001"
    name = "Алла Регрессия"
    _cleanup(store, phone)
    try:
        first_date = _iso(5)
        second_date = _iso(22)

        store.orders._sync_order_to_booking(
            _booking_payload(phone, name, "Пилинг Джесснера срединный", first_date, "12:00"),
            tenant_id=1,
        )
        store.orders._sync_order_to_booking(
            _booking_payload(phone, name, "Новогодние губы (увеличение губ, Корея)", second_date, "09:00"),
            tenant_id=1,
        )

        bookings = store.get_client_bookings(phone=phone)
        assert len(bookings) == 2, f"Ожидалось 2 записи, получено: {bookings}"

        by_date = {b["booking_date"]: b for b in bookings}
        assert first_date in by_date, "Запись на первую дату исчезла — баг вернулся!"
        assert second_date in by_date, "Вторая запись не создана"

        assert by_date[first_date]["booking_time"] == "12:00"
        assert "Пилинг" in by_date[first_date]["service_name"]
        assert by_date[second_date]["booking_time"] == "09:00"
        assert "губы" in by_date[second_date]["service_name"].lower()
        assert by_date[first_date]["id"] != by_date[second_date]["id"]
    finally:
        _cleanup(store, phone)


def test_reschedule_same_service_moves_existing_booking(store):
    """Перенос той же процедуры на другую дату по-прежнему обновляет запись, а не создаёт дубль."""
    phone = "79001110002"
    name = "Владимир Перенос"
    _cleanup(store, phone)
    try:
        old_date = _iso(5)
        new_date = _iso(9)

        store.orders._sync_order_to_booking(
            _booking_payload(phone, name, "Чистка лица + Товар: Крем для век AIVA", old_date, "11:00"),
            tenant_id=1,
        )
        store.orders._sync_order_to_booking(
            _booking_payload(phone, name, "Чистка лица + Товар: Sesderma Hidraderm", new_date, "16:00"),
            tenant_id=1,
        )

        bookings = store.get_client_bookings(phone=phone)
        assert len(bookings) == 1, f"Перенос не должен создавать вторую запись: {bookings}"
        assert bookings[0]["booking_date"] == new_date
        assert bookings[0]["booking_time"] == "16:00"
    finally:
        _cleanup(store, phone)


def test_explicit_reschedule_marker_moves_booking_even_if_service_differs(store):
    """Явный признак переноса в заказе разрешает переписать дату активной брони."""
    phone = "79001110003"
    name = "Ирина Перенос"
    _cleanup(store, phone)
    try:
        old_date = _iso(5)
        new_date = _iso(9)

        store.orders._sync_order_to_booking(
            _booking_payload(phone, name, "Чистка лица", old_date, "11:00"),
            tenant_id=1,
        )
        reschedule = _booking_payload(phone, name, "Чистка лица + пилинг", new_date, "18:00", descr="Перенос записи на вечер")
        store.orders._sync_order_to_booking(reschedule, tenant_id=1)

        bookings = store.get_client_bookings(phone=phone)
        assert len(bookings) == 1, f"Перенос по маркеру должен обновить запись: {bookings}"
        assert bookings[0]["booking_date"] == new_date
        assert bookings[0]["booking_time"] == "18:00"
    finally:
        _cleanup(store, phone)


def test_same_date_clarification_still_deduplicates(store):
    """Уточнение услуги в тот же день и час не создаёт вторую запись."""
    phone = "79001110004"
    name = "Владимир Уточнение"
    _cleanup(store, phone)
    try:
        date_iso = _iso(7)

        store.orders._sync_order_to_booking(
            _booking_payload(phone, name, "Чистка лица + крем для век", date_iso, "11:00"),
            tenant_id=1,
        )
        store.orders._sync_order_to_booking(
            _booking_payload(phone, name, "Чистка лица + крем для век (увлажняющий)", date_iso, "11:00"),
            tenant_id=1,
        )

        bookings = store.get_client_bookings(phone=phone)
        assert len(bookings) == 1, f"Уточнение в тот же слот должно обновлять запись: {bookings}"
        assert "увлажняющий" in bookings[0]["service_name"].lower()
    finally:
        _cleanup(store, phone)


def test_second_booking_creates_separate_order_not_merge(store):
    """Заказ на другую процедуру/дату не должен склеиваться с предыдущим заказом клиента."""
    phone = "79001110005"
    name = "Алла Заказы"
    _cleanup(store, phone)
    try:
        first = _booking_payload(phone, name, "Пилинг Джесснера срединный", _iso(5), "12:00")
        first["products"] = ["Пилинг Джесснера срединный"]
        first_order_id, first_is_new = store.orders.add_or_update_order(first, tenant_id=1)

        second = _booking_payload(phone, name, "Новогодние губы (увеличение губ, Корея)", _iso(22), "09:00")
        second["products"] = ["Новогодние губы (увеличение губ, Корея)"]
        second_order_id, second_is_new = store.orders.add_or_update_order(second, tenant_id=1)

        assert first_is_new is True
        assert second_is_new is True, "Новая запись на другую дату/услугу должна быть отдельным заказом"
        assert first_order_id != second_order_id
    finally:
        _cleanup(store, phone)
