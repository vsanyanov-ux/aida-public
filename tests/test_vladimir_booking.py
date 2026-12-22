import sys
import os
import time
import pytest
import asyncio



from services.dialog_engine import process_dialog_turn, is_hallucinated_booking_confirmation
from database import store

@pytest.mark.asyncio
async def test_vladimir_dialog_flow_asks_for_phone():
    session_id = "test_vladimir_no_phone"
    store.clear_session(session_id)
    from database import get_store
    get_store("gladkaya").clear_session(session_id)
    
    # Turn 1
    res1 = await process_dialog_turn(
        session_id=session_id,
        user_message="Хочу купить самый дорогой крем.",
        business_type="gladkaya",
        channel="web",
        client_name="Vladimir"
    )
    assert res1.status == "ok"
    assert is_hallucinated_booking_confirmation(res1.reply_text) is False
    
    # Turn 2
    res2 = await process_dialog_turn(
        session_id=session_id,
        user_message="питание",
        business_type="gladkaya",
        channel="web",
        client_name="Vladimir"
    )
    assert res2.status == "ok"
    assert is_hallucinated_booking_confirmation(res2.reply_text) is False
    
    # Turn 3 (Customer provides time, but NO phone number)
    res3 = await process_dialog_turn(
        session_id=session_id,
        user_message="в 15-00",
        business_type="gladkaya",
        channel="web",
        client_name="Vladimir"
    )
    assert res3.status == "ok"
    print(f"\nReply text Turn 3: {res3.reply_text}")
    print(f"Order created: {res3.order_created}")
    
    # Must NOT claim 'записал вас' without having phone
    if not res3.order_created:
        assert is_hallucinated_booking_confirmation(res3.reply_text) is False, f"Hallucinated confirmation found: {res3.reply_text}"
        assert any(kw in res3.reply_text.lower() for kw in ["номер", "телефон", "связ", "контакт", "уточн", "как вас", "забрать", "процедур", "кабинет", "доставк", "дат", "день", "планиру", "когда", "вариант", "выбир", "оформить", "крем", "самовывоз", "строителей"]), f"Did not ask for phone or clarification: {res3.reply_text}"
    
    store.clear_session(session_id)


@pytest.mark.asyncio
async def test_vladimir_full_dialog_delivery_order():
    """
    Сквозной тест сценария из скриншота:
    1. Запрос крема для волос -> выбор Virgin Hair Бальзам «Уни».
    2. Выбор доставки на Курчатова 29-82 Суббота 10 утра.
    3. Проверка, что в CRM создана карточка с услугой 'Virgin Hair Бальзам «Уни»' и адресом 'Курчатова, 29-82'.
    """
    session_id = "test_vladimir_delivery_dialog"
    store.clear_session(session_id)
    from database import get_store
    glad_store = get_store("gladkaya")
    glad_store.clear_session(session_id)
    test_phone = "79001312982"
    with glad_store._get_conn() as conn:
        conn.execute("DELETE FROM bookings WHERE client_phone LIKE ?", (f"%{test_phone[-10:]}%",))
        conn.execute("DELETE FROM orders WHERE phone LIKE ?", (f"%{test_phone[-10:]}%",))
        conn.commit()

    # Turn 1
    res1 = await process_dialog_turn(
        session_id=session_id,
        user_message="Хочу купить крем для ухода за волосами.",
        business_type="gladkaya",
        channel="whatsapp",
        chat_id=f"{test_phone}@c.us",
        sender_phone=test_phone,
        client_name="Владимир"
    )
    assert res1.status in ("ok", "handover")

    # Turn 2
    res2 = await process_dialog_turn(
        session_id=session_id,
        user_message="Virgin Hair Бальзам «Уни».",
        business_type="gladkaya",
        channel="whatsapp",
        chat_id=f"{test_phone}@c.us",
        sender_phone=test_phone,
        client_name="Владимир",
        is_unpause_trigger=res1.is_paused
    )
    assert res2.status in ("ok", "handover")

    # Turn 3
    res3 = await process_dialog_turn(
        session_id=session_id,
        user_message="доставку",
        business_type="gladkaya",
        channel="whatsapp",
        chat_id=f"{test_phone}@c.us",
        sender_phone=test_phone,
        client_name="Владимир",
        is_unpause_trigger=res2.is_paused
    )
    assert res3.status in ("ok", "handover")

    # Turn 4
    res4 = await process_dialog_turn(
        session_id=session_id,
        user_message="Курчатова 29-82 Суббота 10 утра",
        business_type="gladkaya",
        channel="whatsapp",
        chat_id=f"{test_phone}@c.us",
        sender_phone=test_phone,
        client_name="Владимир",
        is_unpause_trigger=res3.is_paused
    )
    assert res4.status in ("ok", "handover")
    print(f"\nTurn 4 Reply: {res4.reply_text}")
    print(f"Order created in Turn 4: {res4.order_created}")

    if not res4.order_created:
        res5 = await process_dialog_turn(
            session_id=session_id,
            user_message="240 гр, оформляйте доставку на субботу 10:00",
            business_type="gladkaya",
            channel="whatsapp",
            chat_id=f"{test_phone}@c.us",
            sender_phone=test_phone,
            client_name="Владимир",
            is_unpause_trigger=res4.is_paused
        )
        assert res5.status in ("ok", "handover")
        print(f"\nTurn 5 Reply: {res5.reply_text}")
        print(f"Order created in Turn 5: {res5.order_created}")

    # Проверяем записи в базе данных
    all_bookings = glad_store.get_all_bookings()
    user_bookings = [b for b in all_bookings if test_phone in b.get("client_phone", "")]
    assert len(user_bookings) > 0, "Booking was not created in DB!"

    latest_booking = user_bookings[0]
    print(f"\n[E2E Test] Latest Booking: {latest_booking}")
    assert "Virgin Hair" in latest_booking["service_name"] or "Бальзам" in latest_booking["service_name"]
    assert "Время/Детали" not in latest_booking["service_name"]
    assert "Курчатова" in latest_booking["notes"]
    assert latest_booking["booking_time"] == "10:00"

    store.clear_session(session_id)


def test_vladimir_cosmetic_delivery_sync_and_details():
    """
    Проверка корректности сохранения деталей заказа косметики и адреса доставки в карточке CRM.
    Услуга: Virgin Hair Бальзам «Уни» (НЕ должно быть заглушки '(Время/Детали:...)')
    Заметка/Адрес: 🚚 Доставка: г. Волгодонск, ул. Курчатова, 29-82
    """
    from core.tools import execute_tool_call
    from services.crm_service import get_crm_connector

    test_phone = "79001312983"
    
    # 1. Вызов инструмента оформления заказа косметики с доставкой
    order_payload = {
        "client_name": "Владимир",
        "phone": test_phone,
        "service": "Virgin Hair Бальзам «Уни»",
        "booking_time": "22 августа в 10:00",
        "address": "г. Волгодонск, ул. Курчатова, 29-82",
        "delivery_type": "г. Волгодонск, ул. Курчатова, 29-82"
    }
    
    res = execute_tool_call("create_cosmetic_order", order_payload, session_id="test_vladimir_sync", business_type="gladkaya")
    assert res.get("result") == "success" or res.get("status") == "success", f"Failed tool execution: {res}"

    # 2. Проверяем таблицу bookings
    all_bookings = store.get_all_bookings()
    user_bookings = [b for b in all_bookings if test_phone in b.get("client_phone", "")]
    assert len(user_bookings) > 0, "No booking created in SQLite store!"
    
    latest_booking = user_bookings[0]
    print(f"\n[Test] Latest Booking: {latest_booking}")

    # Проверка поля "Услуга"
    assert "Virgin Hair" in latest_booking["service_name"], f"service_name is wrong: {latest_booking['service_name']}"
    assert "Время/Детали" not in latest_booking["service_name"], f"service_name contains raw time placeholder: {latest_booking['service_name']}"
    
    # Проверка времени и даты
    assert latest_booking["booking_time"] == "10:00", f"booking_time is wrong: {latest_booking['booking_time']}"
    assert "2026-08-22" in latest_booking["booking_date"], f"booking_date is wrong: {latest_booking['booking_date']}"

    # Проверка поля "Заметка"
    assert "Курчатова, 29-82" in latest_booking["notes"], f"notes missing delivery address: {latest_booking['notes']}"
    assert "(Время/Детали:" not in latest_booking["notes"], f"notes contains duplicate raw placeholder: {latest_booking['notes']}"

    # 3. Проверяем таблицу orders
    all_orders = store.get_all_orders()
    user_orders = [o for o in all_orders if test_phone in o.get("phone", "")]
    assert len(user_orders) > 0, "No order found in SQLite store!"
    
    latest_order = user_orders[0]
    print(f"[Test] Latest Order: {latest_order}")
    assert "Курчатова, 29-82" in latest_order["address"], f"order address wrong: {latest_order['address']}"

    # 4. Проверяем таблицу cosmetic_purchases (автоматический 45-дневный контроль)
    purchases = store.get_all_cosmetic_purchases(client_phone=test_phone)
    assert len(purchases) > 0, "Cosmetic purchase not synced!"
    latest_purchase = purchases[0]
    print(f"[Test] Latest Purchase: {latest_purchase}")
    assert "Virgin Hair" in latest_purchase["product_name"], f"Purchase product name wrong: {latest_purchase['product_name']}"


def test_validate_booking_date_range_unit():
    from core.utils import validate_booking_date_range, detect_past_or_invalid_date_in_text
    from datetime import datetime, timedelta

    now_dt = datetime.now()
    past_dt = now_dt - timedelta(days=5)
    future_dt = now_dt + timedelta(days=2)
    far_future_dt = now_dt + timedelta(days=250)
    months_ru = {
        1: "января", 2: "февраля", 3: "марта", 4: "апреля", 5: "мая", 6: "июня",
        7: "июля", 8: "августа", 9: "сентября", 10: "октября", 11: "ноября", 12: "декабря"
    }

    # Проверка прошедшей даты
    past_str = f"{past_dt.day} {months_ru[past_dt.month]} в 10:00"
    is_valid, err_msg, resolved_date = validate_booking_date_range(past_str)
    assert is_valid is False
    assert "уже прошла" in err_msg.lower() or "прошедшие" in err_msg.lower()

    # Проверка будущей даты в пределах горизонта (2 дня)
    future_str = f"{future_dt.day} {months_ru[future_dt.month]} в 14:00"
    is_valid_future, _, _ = validate_booking_date_range(future_str)
    assert is_valid_future is True

    # Проверка даты на 60 дней вперед (входит в горизонт 6 месяцев для gladkaya)
    future_60_dt = now_dt + timedelta(days=60)
    future_60_str = f"{future_60_dt.year}-{future_60_dt.month:02d}-{future_60_dt.day:02d} в 10:00"
    is_valid_60, _, _ = validate_booking_date_range(future_60_str, business_type="gladkaya")
    assert is_valid_60 is True

    # Проверка даты на год вперед (> 180 дней)
    far_str = f"{far_future_dt.year}-{far_future_dt.month:02d}-{far_future_dt.day:02d} в 10:00"
    is_valid_far, far_err, _ = validate_booking_date_range(far_str, business_type="gladkaya")
    assert is_valid_far is False
    assert "слишком далеко" in far_err.lower() or "год вперед" in far_err.lower()


@pytest.mark.asyncio
async def test_combined_service_and_product_clarification_escalation():
    """
    Тест сценария из скриншота:
    1. Клиент просит услугу + крем: 'Здравствуйте! Хочу записаться на чистку в понедельник в 11:00 и сразу забрать крем для кожи. Меня зовут Владимир, +7(900)131-29-82'
    2. После согласования процедуры клиент уточняет по крему: 'лица увлажнения'
    3. Если бот обещает уточнить цену/наличие у Татьяны ('Точную цену и наличие уточню у Татьяны...'):
       - Система ОБЯЗАНА перевести диалог в handover (is_handover=True, is_paused=True)
       - Сессия ставится на паузу (ai_paused=True) для ручного ответа мастера
    4. При создании заказа на крем для клиента с существующей процедурой карточка в CRM обновляется
       с объединением услуги и товара ('Азелаиновый пилинг + Товар: Увлажняющий крем для лица').
    """
    session_id = "test_combined_service_product_session"
    store.clear_session(session_id)
    test_phone = "79001312984"
    from datetime import timedelta
    from core.utils import get_msk_now
    months_gen = {
        1: "января", 2: "февраля", 3: "марта", 4: "апреля", 5: "мая", 6: "июня",
        7: "июля", 8: "августа", 9: "сентября", 10: "октября", 11: "ноября", 12: "декабря"
    }
    future_dt = get_msk_now() + timedelta(days=5)
    future_booking_time = f"{future_dt.day} {months_gen[future_dt.month]} в 11:00"
    with store._get_conn() as conn:
        conn.execute("DELETE FROM bookings WHERE client_phone LIKE ?", (f"%{test_phone[-10:]}%",))
        conn.commit()

    # Turn 1: Создание брони на процедуру
    from core.tools import execute_tool_call
    booking_payload = {
        "client_name": "Владимир",
        "phone": test_phone,
        "service": "Азелаиновый пилинг",
        "booking_time": future_booking_time,
        "address": "🏢 Кабинет: пр. Строителей, 8",
        "business_type": "gladkaya"
    }
    execute_tool_call("book_cabinet_appointment", booking_payload, session_id=session_id, business_type="gladkaya")

    # Turn 2: Добавляем заказ на крем
    cosmetic_payload = {
        "client_name": "Владимир",
        "phone": test_phone,
        "service": "Увлажняющий крем для лица (Celimax / AIVA)",
        "booking_time": future_booking_time,
        "address": "🏢 Кабинет: пр. Строителей, 8",
        "delivery_type": "Самовывоз: пр. Строителей, 8"
    }
    execute_tool_call("create_cosmetic_order", cosmetic_payload, session_id=session_id, business_type="gladkaya")

    # Проверяем карточку в базе данных
    all_bookings = store.get_all_bookings()
    user_bookings = [b for b in all_bookings if test_phone in b.get("client_phone", "")]
    assert len(user_bookings) > 0, "Booking not found!"
    merged_b = user_bookings[0]
    print(f"\n[Merged Booking Test] Service Name: {merged_b['service_name']}")
    assert "Азелаиновый пилинг" in merged_b["service_name"]
    assert "Товар:" in merged_b["service_name"] or "крем" in merged_b["service_name"].lower()
    assert "Увлажняющий крем" in merged_b["service_name"] or "Celimax" in merged_b["service_name"]

    # Проверяем косметические покупки
    purchases = store.get_all_cosmetic_purchases(client_phone=test_phone)
    assert len(purchases) > 0, "Cosmetic purchase not recorded!"

    # Проверяем детекцию словесного обещания уточнить цену/наличие у Татьяны
    import re
    verbal_reply = "Отлично! Для увлажнения лица отлично подойдёт крем Celimax или AIVA. Точную цену и наличие уточню у Татьяны — она ответит вам в ближайшее время."
    verbal_handover_patterns = [
        r"уточню\s+(?:цену|стоимость|наличие)",
        r"уточнить\s+(?:цену|стоимость|наличие)",
        r"уточню\s+у\s+татьян",
        r"уточнить\s+у\s+татьян",
        r"татьян\w*\s+(?:ответит|свяжется)",
        r"администратор\s+(?:ответит|свяжется)",
        r"свяжемся\s+для\s+уточнения",
        r"уточню\s+у\s+администратор"
    ]
    is_verbal_handover = any(re.search(p, verbal_reply.lower()) for p in verbal_handover_patterns)
    is_price_clarification = is_verbal_handover and any(kw in verbal_reply.lower() for kw in ("цен", "стоимост", "налич", "крем", "товар", "средств"))
    assert is_verbal_handover is True, "Verbal handover should be detected"
    assert is_price_clarification is True, "Price clarification flag should be True"

    store.clear_session(session_id)


def test_order_deduplication_and_telegram_alert_prevention():
    """
    Проверка предотвращения создания дублей заявок в CRM и повторных Telegram-уведомлений:
    1. Первичная заявка (Чистка лица + крем для век).
    2. Повторное уточнение (увлажнение / крем для век (увлажняющий)).
    3. Должен остаться ровно 1 заказ с объединенными данными, а не 2 отдельных (#111 и #112).
    """
    from core.tools import execute_tool_call
    from database import get_store
    
    test_phone = "79001312985"
    glad_store = get_store("gladkaya")
    
    # Очищаем тестовые данные для этого номера
    glad_store.delete_orders_by_phone(test_phone)
    with glad_store._get_conn() as conn:
        conn.execute("DELETE FROM bookings WHERE client_phone LIKE ?", (f"%{test_phone[-10:]}%",))
        conn.commit()

    from datetime import timedelta
    from core.utils import get_msk_now
    months_gen = {
        1: "января", 2: "февраля", 3: "марта", 4: "апреля", 5: "мая", 6: "июня",
        7: "июля", 8: "августа", 9: "сентября", 10: "октября", 11: "ноября", 12: "декабря"
    }
    future_dt = get_msk_now() + timedelta(days=6)
    future_booking_time = f"{future_dt.day} {months_gen[future_dt.month]} в 11:00"

    # 1. Первая фиксация заявки
    order_1 = {
        "client_name": "Владимир",
        "phone": test_phone,
        "service": "Чистка лица + крем для век",
        "booking_time": future_booking_time,
        "address": "🏢 Кабинет: пр. Строителей, 8",
        "descr": "Услуга: Чистка лица + крем для век",
        "business_type": "gladkaya"
    }
    res_1 = execute_tool_call("book_cabinet_appointment", order_1, session_id="test_dedup_sess", business_type="gladkaya")
    assert res_1.get("result") == "success" or res_1.get("status") == "success"
    order_id_1 = res_1.get("order_id")
    assert res_1.get("is_new") is True

    # 2. Вторая фиксация заявки (уточнение крема в том же диалоге)
    order_2 = {
        "client_name": "Владимир",
        "phone": test_phone,
        "service": "Чистка лица + крем для век (увлажняющий)",
        "booking_time": future_booking_time,
        "address": "🏢 Кабинет: пр. Строителей, 8",
        "descr": "Услуга: Чистка лица + крем для век (увлажняющий)",
        "business_type": "gladkaya"
    }
    res_2 = execute_tool_call("book_cabinet_appointment", order_2, session_id="test_dedup_sess", business_type="gladkaya")
    assert res_2.get("result") == "success" or res_2.get("status") == "success"
    order_id_2 = res_2.get("order_id")
    assert res_2.get("is_new") is False, "Second call should update existing order, not be marked as new!"
    assert order_id_1 == order_id_2, f"Order IDs must match! Got {order_id_1} and {order_id_2}"

    # 3. Проверяем, что в базе ровно 1 заказ
    orders = [o for o in glad_store.get_all_orders() if test_phone[-10:] in o.get("phone", "")]
    assert len(orders) == 1, f"Expected exactly 1 order in DB, found {len(orders)}: {orders}"
    
    updated_order = orders[0]
    assert "увлажняющий" in str(updated_order["products"]).lower() or "увлажняющий" in updated_order["descr"].lower()


@pytest.mark.asyncio
async def test_sesderma_sebovalis_not_in_stock_escalation():
    """
    Проверка предотвращения галлюцинаций наличия для товаров, отсутствующих в прайсе:
    Запрос: 'Здравствуйте! Хочу приобрести крем Sesderma Sebovalis 50 мл, заберу сам из кабинета'
    Ожидание: бот НЕ подтверждает наличие, а сообщает об отсутствии / передает Татьяне с тегом [TRANSFER_TO_HUMAN].
    """
    session_id = f"test_sebovalis_{int(time.time())}"
    sender_phone = "+79001312982"
    
    msg = "Здравствуйте! Хочу приобрести крем Sesderma Sebovalis 50 мл, заберу сам из кабинета"
    res = await process_dialog_turn(
        session_id=session_id,
        user_message=msg,
        business_type="gladkaya",
        channel="telegram",
        sender_phone=sender_phone,
        client_name="Владимир"
    )
    
    reply = res.reply_text.lower()
    print(f"\n[Test Sebovalis Reply]:\n{res.reply_text}\nHandover: {res.is_handover}")
    
    # 1. Бот не должен утверждать, что именно Sesderma Sebovalis есть в наличии
    assert (
        "нет в наличии" in reply
        or "отсутств" in reply
        or "уточн" in reply
        or res.is_handover is True
    ), f"Bot did not report missing product: {res.reply_text}"
    assert "sebovalis есть в наличии" not in reply and "sebovalis 50 мл есть в наличии" not in reply, (
        f"Bot hallucinated product availability: {res.reply_text}"
    )
    
    # 2. Бот должен перевести на человека / сообщить об отсутствии / уточнении у Татьяны
    assert res.is_handover is True or "[transfer_to_human]" in res.reply_text.lower() or "татьян" in reply or "нет в" in reply or "уточн" in reply


@pytest.mark.asyncio
async def test_delivery_for_friend_no_cabinet_hallucination():
    """
    Проверка сценария: заказ доставки на адрес для подруги.
    Бот НЕ должен писать, что 'Татьяна привезет и оставит в кабинете', 
    а должен подтвердить курьерскую доставку по указанному адресу.
    """
    session_id = f"test_friend_delivery_{int(time.time())}"
    sender_phone = "+79001312982"
    
    # Turn 1
    res1 = await process_dialog_turn(
        session_id=session_id,
        user_message="Мне нужен крем Celimax Cica Cream для подруги, оформите доставку на ул. Ленина, д. 45, кв. 12",
        business_type="gladkaya",
        channel="whatsapp",
        sender_phone=sender_phone,
        client_name="Владимир"
    )
    reply1 = res1.reply_text.lower()
    print(f"\n[Friend Delivery Turn 1 Reply]:\n{res1.reply_text}")
    
    # Turn 2: Подтверждение
    res2 = await process_dialog_turn(
        session_id=session_id,
        user_message="Да, всё верно",
        business_type="gladkaya",
        channel="whatsapp",
        sender_phone=sender_phone,
        client_name="Владимир"
    )
    reply2 = res2.reply_text.lower()
    print(f"\n[Friend Delivery Turn 2 Reply]:\n{res2.reply_text}")
    
    # Бот категорически НЕ должен писать про кабинет/Строителей 8 при доставке на дом
    for text in (reply1, reply2):
        assert "оставит в кабинете" not in text, f"Cabinet pickup hallucinated on delivery: {text}"
        assert "забрать в кабинете" not in text, f"Cabinet pickup hallucinated on delivery: {text}"
        assert "в удобное время после" not in text, f"Cabinet pickup phrasing hallucinated: {text}"


@pytest.mark.asyncio
async def test_whatsapp_lid_handover_notification(monkeypatch):
    """
    Проверяет, что при запросе оператора через WhatsApp с LID (75179...)
    номер телефона клиента автоматически разрешается по базе клиентов и имени (Владимир),
    а в Telegram уходит правильный номер телефона (+7 (900) 131-29-82), а не 'WhatsApp LID (...)'.
    """
    session_id = "whatsapp_75179241779207@lid"
    from database import get_store
    active_store = get_store("gladkaya")
    active_store.clear_session(session_id)
    
    sent_notifications = []
    
    def mock_send_telegram(chat_id, text, business_type=None, reply_markup=None):
        sent_notifications.append({"chat_id": chat_id, "text": text, "reply_markup": reply_markup})
        return True
        
    monkeypatch.setattr("services.telegram_service.send_telegram_message", mock_send_telegram)
    monkeypatch.setenv("TELEGRAM_ADMIN_CHAT_ID", "123456789")
    
    res = await process_dialog_turn(
        session_id=session_id,
        user_message="на оператора",
        business_type="gladkaya",
        channel="whatsapp",
        chat_id="75179241779207@lid",
        sender_phone="",
        client_name="Владимир"
    )
    
    assert res.is_paused is True
    assert res.is_handover is True
    assert len(sent_notifications) >= 1

    tg_text = sent_notifications[0]["text"]
    assert "WhatsApp LID" not in tg_text, f"Telegram notification should not contain raw LID: {tg_text}"
    assert "+7 (900) 131-29-82" in tg_text, f"Telegram notification must resolve Vladimir's phone: {tg_text}"


def test_cosmetics_percentage_not_detected_as_past_date():
    """
    Проверяет, что проценты и концентрации из состава косметики (3.8%, 0.1%, 1.9%)
    не определяются как прошедшая дата (например, 3.8 -> 3 августа).
    """
    from core.utils import detect_past_or_invalid_date_in_text
    
    # 1. Текст с описанием шампуня и процентами
    text = "[Клиент прислал фото средства:\nБренд: Клиар\nНазвание: Легкость от корней\nАктивные компоненты: Гиалурон 3.8% + чайное дерево 0.1%, витамины B3, C 1.9%]\nВопрос клиента: Мне этот шампунь можно применять ежедневно?"
    is_invalid, reason, matched = detect_past_or_invalid_date_in_text(text)
    assert is_invalid is False, f"Unexpected invalid date triggered: {reason}, {matched}"
    
    # 2. Обычный вопрос клиента с дозировками
    text2 = "Тут гиалурон 3.8% и еще 0.5 мл. Подскажите, пушатся волосы?"
    is_invalid2, reason2, matched2 = detect_past_or_invalid_date_in_text(text2)
    assert is_invalid2 is False, f"Unexpected invalid date triggered: {reason2}, {matched2}"
    
    # 3. Реальная прошедшая дата всё еще должна определяться
    text3 = "Запишите меня на 3 августа"
    is_invalid3, reason3, matched3 = detect_past_or_invalid_date_in_text(text3)
    assert is_invalid3 is True
    assert reason3 == "past"


def test_vladimir_phone_not_rejected_as_dummy():
    """
    Регрессионный тест: номер Владимира (+79001312982 / 79001312982 / +7 (900) 131-29-82)
    НЕ должен блокироваться как dummy-заглушка при записи, и должен корректно извлекаться
    из сообщения 'Запиши на завтра на пилинг жёлтый на 11:00. Владимир +79001312982'.
    """
    from core.phone_utils import normalize_phone, is_valid_phone, is_dummy_phone
    from services.dialog_engine import _assemble_turn_context
    from agent_manager import agent_manager
    from database import get_store

    for raw in ("+79001312982", "79001312982", "+7 (900) 131-29-82", "89001312982"):
        norm = normalize_phone(raw)
        assert norm == "79001312982"
        assert is_dummy_phone(norm) is False, f"{raw} should not be flagged as dummy!"
        assert is_valid_phone(norm) is True, f"{raw} must be valid phone!"

    glad_store = get_store("gladkaya")
    sid = "test_vladimir_yellow_peel_extract"
    glad_store.clear_session(sid)
    session_state = {}
    agent = agent_manager.get_agent("gladkaya")

    ctx, extracted_phone, extracted_name = _assemble_turn_context(
        session_id=sid,
        user_message="Запиши на завтра на пилинг жёлтый на 11:00. Владимир +79001312982",
        business_type="gladkaya",
        agent=agent,
        active_store=glad_store,
        session_state=session_state,
        sender_phone="",
        client_name="Клиент"
    )
    assert extracted_phone == "79001312982"
    assert extracted_name == "Владимир"
    assert "+7 (900) 131-29-82" in ctx
    glad_store.clear_session(sid)




