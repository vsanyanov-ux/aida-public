# -*- coding: utf-8 -*-
"""
tests/test_multitenant_hardcode_cleanup.py — Тесты очистки хардкода 2–3 тенантов (Пункт 5 RoadMap).

Проверяет:
1. Динамическую загрузку Telegram-токена для произвольного тенанта (без хардкодных whitelist).
2. Полную изоляцию состояний рассылок между тенантами в campaign_manager.
3. Динамическое определение адреса кабинета в dialog_engine из SQLiteStore активного тенанта.
4. Изолированное сканирование напоминаний (24h/2h) по базам данных всех активных тенантов.
"""

import os
import unittest
from unittest.mock import patch, MagicMock

from core.config import get_telegram_token
from core.db.store import get_store
from services.campaign_manager import get_campaign_status, launch_campaign_async, _campaign_states
from services.reminder_service import get_booking_address, get_booking_place_name, _get_target_stores
from services.dialog_engine import _apply_order_and_cancel_tools


class TestMultitenantHardcodeCleanup(unittest.TestCase):

    def setUp(self):
        import core.tenant as ct
        self._orig_get_all_tenants = ct.get_all_tenants
        def _mock_tenants():
            data = dict(self._orig_get_all_tenants())
            for slug in ("custom_clinic_test", "forma", "it_school"):
                data[slug] = ct._normalize_tenant_entry(slug, {"db_file": f"{slug}.db"})
            return data
        self._patcher = patch.object(ct, "get_all_tenants", side_effect=_mock_tenants)
        self._patcher.start()

    def tearDown(self):
        self._patcher.stop()

    def test_telegram_token_dynamic_for_any_tenant(self):
        """Проверяет, что произвольный тенант (например, 'stomatology') может настроить и получить свой токен из БД."""
        custom_slug = "custom_clinic_test"
        store = get_store(custom_slug)
        store.set_setting("telegram_bot_token", "bot999888777:CUSTOM_SECRET_TOKEN")

        token = get_telegram_token(custom_slug)
        self.assertEqual(token, "bot999888777:CUSTOM_SECRET_TOKEN")

    def test_campaign_manager_multi_tenant_states(self):
        """Проверяет, что запуск кампании в одном тенанте не блокирует и не затирает состояние другого."""
        forma_status = get_campaign_status("forma")
        it_status = get_campaign_status("it_school")
        self.assertEqual(forma_status["business_type"], "forma")
        self.assertEqual(it_status["business_type"], "it_school")

        # Имитируем активную кампанию для forma
        _campaign_states["forma"] = {
            "is_running": True,
            "total": 10,
            "processed": 5,
            "sent": 5,
            "failed": 0,
            "logs": ["Отправка Forma..."],
            "last_updated": 12345.0,
            "business_type": "forma"
        }

        # Проверяем, что it_school не затронут
        self.assertTrue(get_campaign_status("forma")["is_running"])
        self.assertFalse(get_campaign_status("it_school")["is_running"])

        # Очищаем тестовое состояние
        _campaign_states["forma"]["is_running"] = False

    @patch("core.tools.execute_tool_call", return_value={"result": "success"})
    def test_dialog_engine_dynamic_cabinet_address(self, mock_tool):
        """Проверяет, что памятка перед визитом динамически использует salon_address из базы активного тенанта."""
        mock_store = MagicMock()
        mock_store.get_user_by_id.return_value = {
            "salon_address": "г. Волгодонск, бульвар Великой Победы, 13",
            "full_name": "Доктор Тестов"
        }

        order_data = {
            "client_name": "Елена",
            "phone": "+79991284567",
            "service": "Комбинированная чистка лица",
            "date": "2026-11-25",
            "time": "14:00"
        }
        created, reply = _apply_order_and_cancel_tools(
            session_id="test_session",
            ai_raw_reply='{"order": {"client_name": "Елена"}}',
            order_data=order_data,
            cleaned_reply="Отлично, вы записаны!",
            business_type="gladkaya",
            sender_phone="+79991284567",
            chat_id="79991284567@c.us",
            client_name="Елена",
            session_state={},
            active_store=mock_store
        )

        self.assertTrue(created)
        self.assertIn("бульвар Великой Победы, 13", reply)
        self.assertNotIn("пр. Строителей, 8", reply)

    def test_reminder_service_dynamic_location(self):
        """Проверяет получение динамического адреса и названия для тенанта."""
        mock_store = MagicMock()
        mock_store.get_user_by_id.return_value = {
            "salon_address": "г. Москва, ул. Арбат, 25",
            "full_name": "Анна Сидорова"
        }

        booking = {"tenant_id": 1}
        addr = get_booking_address(booking, target_store=mock_store)
        self.assertEqual(addr, "г. Москва, ул. Арбат, 25")

        place = get_booking_place_name(booking, target_store=mock_store)
        self.assertEqual(place, "к мастеру Анна Сидорова")

    def test_reminder_stores_iteration(self):
        """Проверяет, что _get_target_stores возвращает все зарегистрированные тенанты в проде."""
        stores = _get_target_stores()
        slugs = [s[0] for s in stores]
        self.assertIn("gladkaya", slugs)
        self.assertIn("test", slugs)

    def test_order_notes_dynamic_cabinet_per_tenant(self):
        """Проверяет, что не-Гладкая тенанты (test, forma, it_school) не получают чужой адрес 'пр. Строителей, 8' в заметках."""
        test_store = get_store("test")
        glad_store = get_store("gladkaya")

        # 1. Запись на пилинг для test (Александра)
        order_test = {
            "name": "Тестовый Клиент",
            "phone": "79990001122",
            "service": "Желтый (ретиноловый) пилинг (акция 3800)",
            "booking_date": "2026-11-25",
            "booking_time": "14:00",
            "address": "",
            "descr": "Запись через MAX"
        }
        test_store.orders._sync_order_to_booking(order_test)
        b_test = test_store.bookings.get_all_bookings()[-1]
        self.assertNotIn("Строителей", b_test["notes"])
        test_store.bookings.delete_booking(b_test["id"])

        # 2. Запись на пилинг для gladkaya (Татьяна Гладкая) с адресом самовывоза/кабинета
        order_glad = {
            "name": "Клиентка Татьяны",
            "phone": "79990001133",
            "service": "Желтый (ретиноловый) пилинг",
            "booking_date": "2026-11-25",
            "booking_time": "14:00",
            "address": "🏢 Кабинет: пр. Строителей, 8",
            "descr": "Запись через WhatsApp"
        }
        glad_store.orders._sync_order_to_booking(order_glad)
        b_glad = glad_store.bookings.get_client_bookings("79990001133")[-1]
        self.assertIn("Строителей, 8", b_glad["notes"])
        glad_store.bookings.delete_booking(b_glad["id"])


if __name__ == "__main__":
    unittest.main()
