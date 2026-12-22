"""
Unit-тесты для модульной архитектуры базы данных (core.db) и паттерна Репозиторий.
"""

import os
import sys
import io
import tempfile
import unittest

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.db.base import DatabaseConnection
from core.db.store import SQLiteStore, get_store
from core.db.repositories.clients import ClientsRepository
from core.db.repositories.bookings import BookingsRepository
from core.db.repositories.orders import OrdersRepository
from core.db.repositories.cosmetics import CosmeticsRepository
from core.db.repositories.sessions import SessionsRepository
from core.db.repositories.analytics import AnalyticsRepository
from core.db.repositories.telephony import TelephonyRepository
from core.db.repositories.users import UsersRepository


class TestModularDatabase(unittest.TestCase):
    def setUp(self):
        self.temp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.temp_db.close()
        self.store = SQLiteStore(self.temp_db.name)

    def tearDown(self):
        if os.path.exists(self.temp_db.name):
            try:
                os.unlink(self.temp_db.name)
            except Exception:
                pass

    def test_clients_crud_and_normalization(self):
        """Проверка CRUD операций клиентов и автонормализации номеров."""
        repo = self.store.clients
        
        # 1. Создание с телефоном в формате '8900...' -> должно стать '7900...'
        cid = repo.add_client(name="Тестовая Клиентка", phone="8 (918) 123-45-67", balance="500.00")
        self.assertIsNotNone(cid)

        # 2. Поиск по разным вариантам телефона
        c1 = repo.get_client_by_phone("+7 (918) 123-45-67")
        c2 = repo.get_client_by_phone("89181234567")
        c3 = repo.get_client_by_phone("79181234567")

        self.assertIsNotNone(c1)
        self.assertEqual(c1["id"], cid)
        self.assertEqual(c2["id"], cid)
        self.assertEqual(c3["id"], cid)
        self.assertEqual(c1["phone"], "79181234567")

        # 3. Обновление полей
        upd_res = repo.update_client(cid, name="Тестовая Обновленная", balance="1500.00")
        self.assertTrue(upd_res)
        
        c_upd = repo.get_client_by_id(cid)
        self.assertEqual(c_upd["name"], "Тестовая Обновленная")
        self.assertEqual(c_upd["balance"], "1500.00")

        # 4. Поиск
        found = repo.search_clients("Обновленная")
        self.assertEqual(len(found), 1)

        # 5. Удаление
        del_res = repo.delete_client(cid)
        self.assertTrue(del_res)
        self.assertIsNone(repo.get_client_by_id(cid))

    def test_bookings_repository(self):
        """Проверка репозитория записей."""
        repo = self.store.bookings
        bid = repo.add_booking(
            client_name="Анна",
            client_phone="79180000001",
            service_name="Пилинг BioRePeel",
            booking_date="2026-09-01",
            booking_time="14:00",
            notes="Первый визит",
            amount=3500.0
        )
        self.assertIsNotNone(bid)

        b = repo.get_booking_by_id(bid)
        self.assertEqual(b["client_name"], "Анна")
        self.assertEqual(b["amount"], 3500.0)

        # Обновление статуса
        repo.update_booking_status(bid, "confirmed")
        b_upd = repo.get_booking_by_id(bid)
        self.assertEqual(b_upd["status"], "confirmed")

        # Напоминание 24h и 2h
        repo.mark_reminder_sent_24h(bid)
        b_rem = repo.get_booking_by_id(bid)
        self.assertEqual(b_rem["reminder_sent_24h"], 1)
        self.assertEqual(b_rem["reminder_sent_2h"], 0)

        repo.mark_booking_reminder_sent(bid, reminder_type="2h")
        b_rem2 = repo.get_booking_by_id(bid)
        self.assertEqual(b_rem2["reminder_sent_2h"], 1)

    def test_sessions_and_dialog_logs(self):
        """Проверка управления сессиями и несгораемыми логами диалогов."""
        repo = self.store.sessions
        session_id = "test_sess_001"

        repo.append_session_message(session_id, "user", "Привет!", client_phone="79180001122", channel="telegram")
        repo.append_session_message(session_id, "assistant", "Здравствуйте! Чем могу помочь?", client_phone="79180001122", channel="telegram")

        msgs = repo.get_session_messages(session_id)
        self.assertEqual(len(msgs), 2)

        logs = repo.get_dialog_logs(session_id=session_id)
        self.assertEqual(len(logs), 2)
        self.assertEqual(logs[0]["text"], "Привет!")

        # State
        repo.save_session_state(session_id, {"step": "WAITING_TIME", "phone": "79180001122"})
        st = repo.get_session_state(session_id)
        self.assertEqual(st.get("step"), "WAITING_TIME")

    def test_cosmetics_and_reminders(self):
        """Проверка репозитория покупок косметики и напоминаний."""
        repo = self.store.cosmetics
        pid = repo.add_cosmetic_purchase(
            client_name="Ольга",
            client_phone="79185556677",
            product_name="Крем восстанавливающий Cicalfate",
            purchase_date="2026-07-01",
            lifecycle_days=45
        )
        self.assertIsNotNone(pid)

        # Проверка наступления срока
        due = repo.get_due_cosmetic_purchases(target_date="2026-08-28")
        self.assertTrue(len(due) >= 1)

        repo.mark_cosmetic_reminder_sent(pid)
        due_after = repo.get_due_cosmetic_purchases(target_date="2026-08-28")
        self.assertEqual(len(due_after), 0)

    def test_facade_backward_compatibility(self):
        """Проверка полной обратной совместимости вызовов через store."""
        cid = self.store.add_client("Тест Фасад", "79189998877", "100.00")
        self.assertIsNotNone(cid)
        c = self.store.get_client_by_phone("79189998877")
        self.assertEqual(c["name"], "Тест Фасад")


if __name__ == "__main__":
    unittest.main()
