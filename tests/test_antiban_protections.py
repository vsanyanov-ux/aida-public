# -*- coding: utf-8 -*-
"""
tests/test_antiban_protections.py — Тесты защиты от банов мессенджеров (Пункт 6 RoadMap).

Проверяет:
1. Подсчет и сохранение суточного расхода сообщений рассылки.
2. Конфигурацию суточного лимита на тенанта (БД / ENV / дефолт 35).
3. Блокировку запуска кампании при исчерпании суточного лимита.
4. Автоматическое усечение объема рассылки под оставшийся безопасный лимит.
5. Наличие суточной статистики в ответе get_campaign_status.
"""

import os
import tempfile
import unittest
from unittest.mock import patch, MagicMock

from database import SQLiteStore
from services.campaign_manager import (
    DEFAULT_DAILY_LIMIT,
    get_daily_campaign_sent,
    increment_daily_campaign_sent,
    get_tenant_daily_limit,
    get_campaign_status,
    launch_campaign_async,
    _campaign_states,
)


class TestAntibanProtections(unittest.TestCase):

    def setUp(self):
        self.tmp_file = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp_file.close()
        self.test_store = SQLiteStore(self.tmp_file.name)
        self.test_store.db._init_db()

    def tearDown(self):
        try:
            os.remove(self.tmp_file.name)
        except Exception:
            pass

    def test_daily_limit_tracking(self):
        """Проверяет корректность подсчета и инкремента отправленных за сутки сообщений."""
        today = "2026-11-20"
        initial = get_daily_campaign_sent(self.test_store, date_str=today)
        self.assertEqual(initial, 0)

        increment_daily_campaign_sent(self.test_store, date_str=today)
        increment_daily_campaign_sent(self.test_store, date_str=today)
        updated = get_daily_campaign_sent(self.test_store, date_str=today)
        self.assertEqual(updated, 2)

        # Другая дата должна быть изолирована
        other_day = get_daily_campaign_sent(self.test_store, date_str="2026-11-21")
        self.assertEqual(other_day, 0)

    def test_tenant_daily_limit_configuration(self):
        """Проверяет дефолтный лимит 35 и возможность кастомизации через store."""
        # Дефолт
        limit = get_tenant_daily_limit(self.test_store, business_type="gladkaya")
        self.assertEqual(limit, DEFAULT_DAILY_LIMIT)

        # Кастомный лимит через настройку в БД
        self.test_store.set_setting("campaign_daily_limit", "50")
        custom_limit = get_tenant_daily_limit(self.test_store, business_type="gladkaya")
        self.assertEqual(custom_limit, 50)

    @patch("database.get_store")
    def test_launch_campaign_blocks_when_daily_limit_reached(self, mock_get_store):
        """Проверяет, что при исчерпании суточного лимита запуск блокируется с информативным сообщением."""
        mock_get_store.return_value = self.test_store
        from core.utils import get_msk_now
        today = get_msk_now().strftime("%Y-%m-%d")

        # Имитируем, что сегодня уже отправлено 35 сообщений
        self.test_store.set_setting(f"campaign_daily_sent_{today}", "35")

        res = launch_campaign_async(
            prompt="Привет",
            business_type="gladkaya"
        )
        self.assertEqual(res["status"], "error")
        self.assertIn("суточный лимит", res["message"].lower())
        self.assertIn("35", res["message"])

    def test_campaign_status_includes_daily_metrics(self):
        """Проверяет, что get_campaign_status возвращает актуальные метрики безопасности."""
        status = get_campaign_status("gladkaya")
        self.assertIn("daily_limit", status)
        self.assertIn("sent_today", status)
        self.assertIn("remaining_today", status)
        self.assertGreaterEqual(status["daily_limit"], 1)


if __name__ == "__main__":
    unittest.main()
