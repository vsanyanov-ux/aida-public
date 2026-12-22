import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient
from main import app
from database import get_store
from services.call_bridge_service import handle_incoming_call, format_bridge_message

class TestCallBridge(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.store = get_store("gladkaya")
        # Очищаем тестовые события
        with self.store._get_conn() as conn:
            conn.execute("DELETE FROM call_bridge_events WHERE caller_phone LIKE '79998880011' OR caller_phone LIKE '79185554433'")
            conn.commit()

        self.store.update_call_bridge_settings("gladkaya", {
            "enabled": True,
            "preferred_channel": "sms_only", # Для быстроты тестов без таймаутов WhatsApp Web
            "sms_provider": "mock",
            "sms_api_key": "",
            "message_template": "Здравствуйте! Не успела ответить: {link}",
            "telegram_bot_username": "GladkayaBeautyBot",
            "whatsapp_phone": "79001312982",
            "rate_limit_minutes": 15
        })

    def test_format_bridge_message(self):
        template = "Привет! Запишитесь онлайн: {link}. Ваш номер: {phone}"
        msg = format_bridge_message(
            template=template,
            caller_phone="79991234567",
            telegram_bot_username="TestBot",
            whatsapp_phone="79001312982"
        )
        self.assertIn("https://t.me/TestBot?start=call_79991234567", msg)
        self.assertIn("+7 (999) 123-45-67", msg)

    def test_handle_incoming_call_valid(self):
        res = handle_incoming_call(
            raw_phone="+7 (999) 777-66-55",
            provider="mango_office",
            call_type="missed",
            business_type="gladkaya",
            force=True
        )
        self.assertTrue(res["success"])
        self.assertEqual(res["phone"], "79997776655")
        self.assertEqual(res["status"], "sent")
        self.assertTrue("whatsapp" in res["channels"] or "sms" in res["channels"])

        # Проверяем, что клиент создался в CRM
        clients = self.store.get_all_clients()
        self.assertTrue(any(c.get("phone") == "79997776655" for c in clients))

    def test_handle_incoming_call_invalid_phone(self):
        res = handle_incoming_call(
            raw_phone="12345",
            provider="generic",
            business_type="gladkaya",
            force=True
        )
        self.assertFalse(res["success"])
        self.assertIn("Невалидный номер", res["error"])

    def test_rate_limiting(self):
        phone = "+7 (999) 888-00-11"
        # Первый вызов
        res1 = handle_incoming_call(raw_phone=phone, business_type="gladkaya", force=False)
        self.assertTrue(res1["success"])
        self.assertEqual(res1["status"], "sent")

        # Второй повторный вызов сразу же (без force)
        res2 = handle_incoming_call(raw_phone=phone, business_type="gladkaya", force=False)
        self.assertTrue(res2["success"])
        self.assertEqual(res2["status"], "rate_limited")

    def test_telephony_webhook_json(self):
        payload = {
            "phone": "+79185554433",
            "event": "missed_call",
            "source": "mts_exolve"
        }
        response = self.client.post("/api/telephony/webhook?business_type=gladkaya", json=payload)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["phone"], "79185554433")

    def test_telephony_webhook_mango_format(self):
        payload = {
            "from": "79051239988",
            "disconnect_reason": "1100"
        }
        response = self.client.post("/api/telephony/webhook?business_type=gladkaya", json=payload)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["phone"], "79051239988")

if __name__ == "__main__":
    unittest.main()
