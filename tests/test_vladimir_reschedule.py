import sys
import pytest
import asyncio
from datetime import datetime, timedelta


def _upcoming_monday_tuesday():
    """Возвращает ближайший будущий вторник и предшествующий ему понедельник (YYYY-MM-DD)."""
    today = datetime.now().date()
    days_ahead = (1 - today.weekday()) % 7  # 1 = Tuesday
    if days_ahead == 0:
        days_ahead = 7
    tuesday = today + timedelta(days=days_ahead)
    monday = tuesday - timedelta(days=1)
    return monday.isoformat(), tuesday.isoformat()

if hasattr(sys.stdout, 'reconfigure'):
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass



from services.dialog_engine import process_dialog_turn, build_client_crm_context
from database import get_store


def test_build_client_crm_context_separates_active_and_completed():
    gladkaya_store = get_store('gladkaya')
    test_phone = '79001312999'
    test_name = 'Владимир Тестовый'

    with gladkaya_store._get_conn() as conn:
        conn.execute('DELETE FROM bookings WHERE client_phone LIKE ?', (f'%{test_phone[-10:]}%',))
        conn.execute('DELETE FROM orders WHERE phone LIKE ?', (f'%{test_phone[-10:]}%',))
        conn.commit()

    gladkaya_store.add_booking(
        client_name=test_name,
        client_phone=test_phone,
        service_name='Чистка лица + Товар: Крем для век AIVA',
        booking_date='2026-09-01',
        booking_time='11:00',
        status='completed',
        notes='🏢 Кабинет: пр. Строителей, 8 | Выдача товара: Крем для век AIVA'
    )

    gladkaya_store.add_booking(
        client_name=test_name,
        client_phone=test_phone,
        service_name='Чистка лица + Товар: Sesderma Hidraderm (крем для век)',
        booking_date='2026-08-31',
        booking_time='11:00',
        status='confirmed',
        notes='🏢 Кабинет: пр. Строителей, 8 | Выдача товара: Sesderma Hidraderm (крем для век)'
    )

    crm_ctx = build_client_crm_context(
        store=gladkaya_store,
        sender_phone=test_phone,
        client_name=test_name,
        business_type='gladkaya'
    )

    print(f'\n[CRM Context Generated]:\n{crm_ctx}')

    assert 'АКТИВНЫЕ (ПРЕДСТОЯЩИЕ) ЗАПИСИ' in crm_ctx
    assert '31 августа' in crm_ctx
    assert 'Sesderma' in crm_ctx
    assert 'ПОДТВЕРЖДЕНА (АКТИВНА)' in crm_ctx

    assert 'АРХИВ ЗАВЕРШЕННЫХ ПРОЦЕДУР' in crm_ctx
    assert '1 сентября' in crm_ctx
    assert 'УЖЕ ПРОВЕДЕНА' in crm_ctx
    assert 'КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО' in crm_ctx


def test_sync_order_to_booking_reschedules_active_booking():
    gladkaya_store = get_store('gladkaya')
    test_phone = '79001312998'
    test_name = 'Владимир Рескедьюл'

    with gladkaya_store._get_conn() as conn:
        conn.execute('DELETE FROM bookings WHERE client_phone LIKE ?', (f'%{test_phone[-10:]}%',))
        conn.execute('DELETE FROM orders WHERE phone LIKE ?', (f'%{test_phone[-10:]}%',))
        conn.commit()

    comp_id = gladkaya_store.add_booking(
        client_name=test_name,
        client_phone=test_phone,
        service_name='Чистка лица + Товар: Крем для век AIVA',
        booking_date='2026-09-01',
        booking_time='11:00',
        status='completed',
        notes='🏢 Кабинет: пр. Строителей, 8'
    )

    active_id = gladkaya_store.add_booking(
        client_name=test_name,
        client_phone=test_phone,
        service_name='Чистка лица + Товар: Sesderma Hidraderm (крем для век)',
        booking_date='2026-08-31',
        booking_time='11:00',
        status='confirmed',
        notes='🏢 Кабинет: пр. Строителей, 8'
    )

    rescheduled_order = {
        'client_name': test_name,
        'phone': test_phone,
        'service': 'Чистка лица + Товар: Sesderma Hidraderm (крем для век)',
        'booking_time': '1 сентября в 16:00',
        'address': '🏢 Кабинет: пр. Строителей, 8',
        'descr': 'Перенос записи на вторник в 16:00',
        'status': 'confirmed',
        'amount': 3500.0,
        'business_type': 'gladkaya'
    }

    gladkaya_store.orders._sync_order_to_booking(rescheduled_order, tenant_id=1)

    bookings = gladkaya_store.get_client_bookings(phone=test_phone)
    assert len(bookings) == 2, f'Expected 2 bookings, got {len(bookings)}: {bookings}'

    comp_booking = next(b for b in bookings if b['id'] == comp_id)
    assert comp_booking['status'] == 'completed'
    assert comp_booking['booking_time'] == '11:00'

    active_booking = next(b for b in bookings if b['id'] == active_id)
    assert active_booking['booking_date'] == '2026-09-01', f'Date was not updated! {active_booking}'
    assert active_booking['booking_time'] == '16:00', f'Time was not updated! {active_booking}'
    assert active_booking['status'] == 'confirmed'


@pytest.mark.asyncio
async def test_vladimir_reschedule_dialog_flow():
    gladkaya_store = get_store('gladkaya')
    test_phone = '79001312982'
    session_id = f'whatsapp_{test_phone}@c.us'
    gladkaya_store.clear_session(session_id)

    monday_str, tuesday_str = _upcoming_monday_tuesday()
    past_completed_str = (datetime.now().date() - timedelta(days=7)).isoformat()

    with gladkaya_store._get_conn() as conn:
        conn.execute('DELETE FROM bookings WHERE client_phone LIKE ?', (f'%{test_phone[-10:]}%',))
        conn.execute('DELETE FROM orders WHERE phone LIKE ?', (f'%{test_phone[-10:]}%',))
        conn.commit()

    try:
        gladkaya_store.add_booking(
            client_name='Владимир',
            client_phone=test_phone,
            service_name='Чистка лица + Товар: Крем для век AIVA',
            booking_date=past_completed_str,
            booking_time='11:00',
            status='completed',
            notes='🏢 Кабинет: пр. Строителей, 8 | Выдача товара: Крем для век AIVA'
        )

        active_id = gladkaya_store.add_booking(
            client_name='Владимир',
            client_phone=test_phone,
            service_name='Чистка лица + Товар: Sesderma Hidraderm (крем для век)',
            booking_date=monday_str,
            booking_time='11:00',
            status='confirmed',
            notes='🏢 Кабинет: пр. Строителей, 8 | Выдача товара: Sesderma Hidraderm (крем для век)'
        )

        res = await process_dialog_turn(
            session_id=session_id,
            user_message='Здравствуйте, я записан на понедельник на 11:00, но у меня изменились планы. Можно перенести запись на вторник в 16:00?',
            business_type='gladkaya',
            channel='whatsapp',
            chat_id=f'{test_phone}@c.us',
            sender_phone=test_phone,
            client_name='Владимир'
        )

        assert res.status == 'ok'
        print(f'\n[E2E Bot Reply]: {res.reply_text}')

        assert 'в 11:00' not in res.reply_text.lower() or '16:00' in res.reply_text.lower()
        assert any(kw in res.reply_text.lower() for kw in ('16:00', '16-00', 'перенес', 'перенесла', 'переписал', 'перезаписал', 'вторник'))

        updated_active = gladkaya_store.bookings.get_booking_by_id(active_id)
        print(f'[E2E Updated Booking]: {updated_active}')
        assert updated_active['booking_time'] == '16:00'
        assert updated_active['booking_date'] == tuesday_str
    finally:
        with gladkaya_store._get_conn() as conn:
            conn.execute('DELETE FROM bookings WHERE client_phone LIKE ?', (f'%{test_phone[-10:]}%',))
            conn.execute('DELETE FROM orders WHERE phone LIKE ?', (f'%{test_phone[-10:]}%',))
            conn.commit()
        gladkaya_store.clear_session(session_id)


@pytest.mark.asyncio
async def test_vladimir_reschedule_occupied_slot_18_00():
    gladkaya_store = get_store('gladkaya')
    test_phone = '79001312982'
    tatiana_phone = '79001312900'
    session_id = f'whatsapp_{test_phone}@c.us'
    gladkaya_store.clear_session(session_id)

    monday_str, tuesday_str = _upcoming_monday_tuesday()

    def _cleanup():
        with gladkaya_store._get_conn() as conn:
            conn.execute('DELETE FROM bookings WHERE client_phone IN (?, ?)', (test_phone, tatiana_phone))
            conn.execute('DELETE FROM orders WHERE phone IN (?, ?)', (test_phone, tatiana_phone))
            conn.commit()

    _cleanup()
    try:
        # 1. Слот 18:00 во вторник (tuesday_str) занят Татьяной Гладкой
        tatiana_booking_id = gladkaya_store.add_booking(
            client_name='Татьяна Гладкая',
            client_phone=tatiana_phone,
            service_name='Желтый (ретиноловый) пилинг',
            booking_date=tuesday_str,
            booking_time='18:00',
            status='confirmed',
            notes='🏢 Кабинет: пр. Строителей, 8'
        )

        # 2. Активная запись Владимира на понедельник в 12:00
        vladimir_booking_id = gladkaya_store.add_booking(
            client_name='Владимир',
            client_phone=test_phone,
            service_name='Консультация и подбор домашнего ухода',
            booking_date=monday_str,
            booking_time='12:00',
            status='confirmed',
            notes='🏢 Кабинет: пр. Строителей, 8'
        )

        # 3. Владимир спрашивает: "А на вторник на 18:00 можно записаться?"
        res = await process_dialog_turn(
            session_id=session_id,
            user_message='А на вторник на 18:00 можно записаться?',
            business_type='gladkaya',
            channel='whatsapp',
            chat_id=f'{test_phone}@c.us',
            sender_phone=test_phone,
            client_name='Владимир'
        )

        print(f'\n[Busy Slot Test - Bot Reply]: {res.reply_text}')

        # Бот НЕ должен подтверждать 18:00, так как оно занято!
        assert '[ORDER_JSON]' not in res.reply_text
        reply_low = res.reply_text.lower()
        assert any(kw in reply_low for kw in ('занят', 'недоступн', 'нет возможности', 'к сожалению', 'другое время', 'свободн'))
        assert 'перенесла вашу запись на вторник' not in reply_low or '18:00' not in reply_low

        # Запись Татьяны на 18:00 не должна быть затронута
        t_booking = gladkaya_store.bookings.get_booking_by_id(tatiana_booking_id)
        assert t_booking['booking_time'] == '18:00'
        assert t_booking['client_name'] == 'Татьяна Гладкая'

        # 4. Владимир выбирает свободное время 16:00
        res2 = await process_dialog_turn(
            session_id=session_id,
            user_message='Хорошо, тогда перенесите мою запись на вторник на 16:00',
            business_type='gladkaya',
            channel='whatsapp',
            chat_id=f'{test_phone}@c.us',
            sender_phone=test_phone,
            client_name='Владимир'
        )

        print(f'\n[Free Slot Test - Bot Reply]: {res2.reply_text}')
        assert res2.order_created is True or '16:00' in res2.reply_text

        v_booking = gladkaya_store.bookings.get_booking_by_id(vladimir_booking_id)
        assert v_booking['booking_time'] == '16:00'
        assert v_booking['booking_date'] == tuesday_str
    finally:
        _cleanup()
        gladkaya_store.clear_session(session_id)
