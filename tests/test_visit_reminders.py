import unittest
from datetime import datetime, timedelta
from unittest.mock import patch, MagicMock
from database import store, SQLiteStore
from services.reminder_service import (
    check_and_send_24h_reminders,
    check_and_send_2h_reminders,
    check_and_send_noshow_followups,
    check_and_send_all_booking_reminders,
    get_booking_place_name,
    get_booking_address
)


from core.utils import get_msk_now


class TestVisitReminders(unittest.TestCase):
    def setUp(self):
        self.test_store = SQLiteStore(':memory:')

    def test_get_booking_address_and_place_name(self):
        booking = {'tenant_id': 1}
        addr = get_booking_address(booking)
        self.assertTrue(len(addr) > 0)

        place = get_booking_place_name(booking)
        self.assertTrue(len(place) > 0)

    @patch('services.reminder_service.store')
    @patch('services.reminder_service.send_whatsapp_message')
    def test_24h_reminder_flow(self, mock_send_wa, mock_store):
        tomorrow = get_msk_now() + timedelta(hours=24)
        mock_booking = {
            'id': 101,
            'client_name': 'Елена',
            'client_phone': '79991234567',
            'service_name': 'Ультразвуковая чистка',
            'booking_date': tomorrow.strftime('%Y-%m-%d'),
            'booking_time': tomorrow.strftime('%H:%M'),
            'status': 'confirmed',
            'reminder_sent_24h': 0,
            'reminder_sent_2h': 0,
            'tenant_id': 1
        }
        mock_store.get_all_bookings.return_value = [mock_booking]
        mock_store.get_user_by_id.return_value = {'salon_address': 'г. Ростов-на-Дону, ул. Горького, 130', 'full_name': 'Татьяна Гладкая'}

        count = check_and_send_24h_reminders()
        self.assertEqual(count, 1)
        mock_send_wa.assert_called_once()
        sent_text = mock_send_wa.call_args[0][1]
        self.assertIn('Елена', sent_text)
        self.assertIn('Ультразвуковая чистка', sent_text)
        self.assertIn('завтра', sent_text)
        mock_store.mark_booking_reminder_sent.assert_called_with(101, reminder_type='24h')

    @patch('services.reminder_service.store')
    @patch('services.reminder_service.send_whatsapp_message')
    def test_2h_reminder_flow(self, mock_send_wa, mock_store):
        in_two_hours = get_msk_now() + timedelta(hours=2)
        mock_booking = {
            'id': 202,
            'client_name': 'Мария',
            'client_phone': '79998765432',
            'service_name': 'Пилинг BioRePeel',
            'booking_date': in_two_hours.strftime('%Y-%m-%d'),
            'booking_time': in_two_hours.strftime('%H:%M'),
            'status': 'confirmed',
            'reminder_sent_24h': 1,
            'reminder_sent_2h': 0,
            'tenant_id': 1
        }
        mock_store.get_all_bookings.return_value = [mock_booking]
        mock_store.get_user_by_id.return_value = {'salon_address': 'г. Ростов-на-Дону, ул. Горького, 130', 'full_name': 'Татьяна Гладкая'}

        count = check_and_send_2h_reminders()
        self.assertEqual(count, 1)
        mock_send_wa.assert_called_once()
        sent_text = mock_send_wa.call_args[0][1]
        self.assertIn('Мария', sent_text)
        self.assertIn('через 2 часа', sent_text)
        self.assertIn('Горького, 130', sent_text)
        mock_store.mark_booking_reminder_sent.assert_called_with(202, reminder_type='2h')

    @patch('services.reminder_service.store')
    @patch('services.reminder_service.send_whatsapp_message')
    def test_past_booking_no_reminder(self, mock_send_wa, mock_store):
        # Если запись была 39 минут назад — напоминание НЕ должно отправляться
        past_time = get_msk_now() - timedelta(minutes=39)
        mock_booking = {
            'id': 303,
            'client_name': 'Владимир',
            'client_phone': '79990000000',
            'service_name': 'Консультация',
            'booking_date': past_time.strftime('%Y-%m-%d'),
            'booking_time': past_time.strftime('%H:%M'),
            'status': 'confirmed',
            'reminder_sent_24h': 0,
            'reminder_sent_2h': 0,
            'tenant_id': 1
        }
        mock_store.get_all_bookings.return_value = [mock_booking]

        count_2h = check_and_send_2h_reminders()
        count_24h = check_and_send_24h_reminders()
        self.assertEqual(count_2h, 0)
        self.assertEqual(count_24h, 0)
        mock_send_wa.assert_not_called()

    @patch('services.reminder_service.check_and_send_24h_reminders', return_value=2)
    @patch('services.reminder_service.check_and_send_2h_reminders', return_value=1)
    @patch('services.reminder_service.check_and_send_noshow_followups', return_value=1)
    def test_all_booking_reminders(self, mock_noshow, mock_2h, mock_24h):
        res = check_and_send_all_booking_reminders()
        self.assertEqual(res['sent_24h'], 2)
        self.assertEqual(res['sent_2h'], 1)
        self.assertEqual(res['sent_noshow'], 1)
        self.assertEqual(res['total'], 4)

    @patch('services.reminder_service.send_whatsapp_message')
    @patch('services.reminder_service.store')
    def test_noshow_followup_flow(self, mock_store, mock_send_wa):
        # Запись была 2 часа назад по МСК, статус new (клиент не пришел)
        past_time = get_msk_now() - timedelta(hours=2)
        mock_booking = {
            'id': 777,
            'client_name': 'Елена',
            'client_phone': '+79998887766',
            'service_name': 'Консультация косметолога',
            'booking_date': past_time.strftime('%Y-%m-%d'),
            'booking_time': past_time.strftime('%H:%M'),
            'status': 'new',
            'reminder_sent_24h': 1,
            'reminder_sent_2h': 1,
            'reminder_sent_noshow': 0,
            'tenant_id': 1
        }
        mock_store.get_all_bookings.return_value = [mock_booking]

        count = check_and_send_noshow_followups()
        self.assertEqual(count, 1)
        mock_send_wa.assert_called_once()
        sent_text = mock_send_wa.call_args[0][1]
        self.assertIn("Мы ждали вас сегодня", sent_text)
        self.assertIn("перенести вашу запись", sent_text)
        self.assertIn("удалось ли вам дойти", sent_text)
        mock_store.mark_booking_reminder_sent.assert_called_with(777, reminder_type="noshow")

    @patch('services.reminder_service.store')
    @patch('services.reminder_service.send_whatsapp_message')
    def test_noshow_safe_window_does_not_fire_at_one_hour(self, mock_send_wa, mock_store):
        # Ровно через 1 час (60 мин) клиенту еще НЕ должно отправляться сообщение о неявке (безопасное окно >= 2 часов)
        one_hour_ago = get_msk_now() - timedelta(minutes=65)
        mock_booking = {
            'id': 888,
            'client_name': 'Любовь Денисова',
            'client_phone': '+79518288197',
            'service_name': 'Желтый (ретиноевый) пилинг',
            'booking_date': one_hour_ago.strftime('%Y-%m-%d'),
            'booking_time': one_hour_ago.strftime('%H:%M'),
            'status': 'new',
            'reminder_sent_24h': 1,
            'reminder_sent_2h': 1,
            'reminder_sent_noshow': 0,
            'tenant_id': 1
        }
        mock_store.get_all_bookings.return_value = [mock_booking]

        count = check_and_send_noshow_followups()
        self.assertEqual(count, 0)
        mock_send_wa.assert_not_called()

    @patch('services.maxbot_service.notify_admins_max')
    @patch('services.reminder_service.store')
    def test_master_gate_visit_verification_in_max(self, mock_store, mock_notify_max):
        from services.reminder_service import check_and_send_master_visit_verifications
        # Через 1.5 часа после начала приёма мастеру в MAX должен прийти запрос с кнопками
        past_time = get_msk_now() - timedelta(hours=1, minutes=30)
        mock_booking = {
            'id': 999,
            'client_name': 'Любовь Денисова',
            'client_phone': '79518288197',
            'service_name': 'Желтый (ретиноевый) пилинг',
            'booking_date': past_time.strftime('%Y-%m-%d'),
            'booking_time': past_time.strftime('%H:%M'),
            'status': 'new',
            'notes': '',
            'reminder_sent_noshow': 0,
            'tenant_id': 1
        }
        mock_store.get_all_bookings.return_value = [mock_booking]
        mock_notify_max.return_value = ['13649703']

        count = check_and_send_master_visit_verifications()
        self.assertEqual(count, 1)
        mock_notify_max.assert_called_once()

        # Проверяем текст и инлайн-кнопки для мастера
        call_args = mock_notify_max.call_args
        msg_text = call_args[0][0]
        reply_markup = call_args[1].get('reply_markup') or {}
        self.assertIn("Контроль визита", msg_text)
        self.assertIn("Любовь Денисова", msg_text)
        self.assertIn("Желтый (ретиноевый) пилинг", msg_text)

        buttons = reply_markup.get("inline_keyboard", [])[0]
        self.assertEqual(buttons[0]["callback_data"], "booking_done_999")
        self.assertEqual(buttons[1]["callback_data"], "booking_noshow_999")

        # Проверяем, что в заметки добавился маркер [master_prompted]
        mock_store.update_booking.assert_called_with(999, notes="[master_prompted]")


if __name__ == '__main__':
    unittest.main()
