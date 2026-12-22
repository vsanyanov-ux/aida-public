# -*- coding: utf-8 -*-
import unittest
from unittest.mock import patch, MagicMock
import os
import sys

# Add project root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from core.phone_utils import normalize_phone
from services.campaign_manager import _run_campaign_thread, load_salon_clients
from api.reactivation import StartReactivationRequest, LaunchCampaignRequest


class TestTargetedCampaign(unittest.TestCase):

    def test_launch_campaign_request_target_phones(self):
        req = LaunchCampaignRequest(
            prompt="Test promo",
            delay_sec=1.0,
            limit=5,
            target_phones=["+7 (999) 123-45-67", "89185261444"]
        )
        self.assertEqual(len(req.target_phones), 2)
        self.assertIn("+7 (999) 123-45-67", req.target_phones)

    def test_start_reactivation_request_target_phones(self):
        req = StartReactivationRequest(
            prompt="Personal advice",
            target_phones=["79185261444"]
        )
        self.assertEqual(len(req.target_phones), 1)
        self.assertEqual(req.target_phones[0], "79185261444")

    @patch("services.whatsapp_service.send_whatsapp_message")
    @patch("services.campaign_manager.load_salon_clients")
    @patch("database.get_store")
    def test_targeted_campaign_filtering(self, mock_get_store, mock_load_clients, mock_send_wa):
        fake_store = MagicMock()
        fake_store.get_session_state.side_effect = lambda *a, **kw: {}
        fake_store.get_session_messages.side_effect = lambda *a, **kw: []
        fake_store.get_all_sessions.return_value = {}
        fake_store.get_all_session_states.return_value = {}
        fake_store.get_client_by_phone.return_value = None
        fake_store.get_setting.return_value = ""
        mock_get_store.return_value = fake_store
        # Mock 4 clients in database
        mock_load_clients.return_value = [
            {"name": "Client 1", "phone": "79181111111", "balance": "1000 р."},
            {"name": "Client 2", "phone": "79182222222", "balance": "500 р."},
            {"name": "Client 3", "phone": "79183333333", "balance": "0 р."},
            {"name": "Client 4", "phone": "79184444444", "balance": "0 р."},
        ]
        mock_send_wa.return_value = {"status": "success"}

        # Only select Client 2 and Client 4
        selected_targets = ["+7 (918) 222-22-22", "89184444444"]

        # Run campaign thread with selected targets
        _run_campaign_thread(
            prompt="Тестовая рассылка",
            delay_sec=0.01,
            limit=0,
            target_phones=selected_targets,
            business_type="gladkaya"
        )

        # Check that WhatsApp message was sent ONLY to the 2 selected clients
        self.assertEqual(mock_send_wa.call_count, 2)
        sent_chat_ids = [call.args[0] for call in mock_send_wa.call_args_list]
        self.assertIn("79182222222@c.us", sent_chat_ids)
        self.assertIn("79184444444@c.us", sent_chat_ids)
        self.assertNotIn("79181111111@c.us", sent_chat_ids)
        self.assertNotIn("79183333333@c.us", sent_chat_ids)


if __name__ == "__main__":
    unittest.main()
