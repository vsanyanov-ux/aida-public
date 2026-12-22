from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient

from core.db.store import SQLiteStore
from main import app
from services.reminder_service import send_noshow_client_message


def test_noshow_routes_to_clients_active_max_personal_session(tmp_path):
    """Если клиент общался в max_personal, напоминание о неявке должно идти в max_personal, даже при primary_channel='whatsapp'."""
    local_store = SQLiteStore(str(tmp_path / "test_route.db"))
    phone = "79001312982"
    local_store.append_session_message(f"max_personal_{phone}", "user", "Хочу записаться на консультацию")
    local_store.save_session_state(f"max_personal_{phone}", {"max_chat_id": "99887766"})

    booking = {
        "id": 104,
        "client_name": "Владимир",
        "client_phone": phone,
        "service_name": "Консультация по подбору ухода",
        "tenant_id": 1,
    }

    with patch("core.tenant.get_tenant_primary_channel", return_value="whatsapp"), \
         patch("services.reminder_service.send_max_personal_message", return_value={"idMessage": "msg_1"}) as mock_max_p, \
         patch("services.reminder_service.send_whatsapp_message") as mock_wa:
        ok = send_noshow_client_message(booking, business_type="gladkaya", target_store=local_store)

    assert ok is True
    mock_max_p.assert_called_once()
    assert mock_max_p.call_args[0][0] == "99887766"
    mock_wa.assert_not_called()

    msgs = local_store.get_session_messages(f"max_personal_{phone}")
    assert any("Консультация по подбору ухода" in (m.get("text") or m.get("content") or "") for m in msgs)


def test_noshow_returns_false_when_whatsapp_falls_back_to_mock_in_prod(tmp_path):
    """В боевом режиме fallback send_whatsapp_message в mock (при 503 от моста) должен возвращать False."""
    local_store = SQLiteStore(str(tmp_path / "test_mock_fail.db"))
    phone = "79001312983"
    booking = {
        "id": 105,
        "client_name": "Анна",
        "client_phone": phone,
        "service_name": "Пилинг",
        "tenant_id": 1,
    }

    with patch("core.tenant.get_tenant_primary_channel", return_value="whatsapp"), \
         patch("services.maxbot_service.is_test_environment", return_value=False), \
         patch("services.reminder_service._is_store_mocked", return_value=False), \
         patch("services.reminder_service.send_whatsapp_message", return_value={"status": "mock", "chatId": f"{phone}@c.us"}):
        ok = send_noshow_client_message(booking, business_type="gladkaya", target_store=local_store)

    assert ok is False
    assert local_store.get_session_messages(f"whatsapp_{phone}@c.us") == []


def test_noshow_returns_false_on_channel_error_dict(tmp_path):
    """При возврате {'status': 'error'} от канала отправки send_noshow_client_message должна вернуть False."""
    local_store = SQLiteStore(str(tmp_path / "test_err_dict.db"))
    phone = "79001312984"
    local_store.append_session_message(f"max_personal_{phone}", "user", "Привет")

    booking = {
        "id": 106,
        "client_name": "Иван",
        "client_phone": phone,
        "service_name": "Чистка",
        "tenant_id": 1,
    }

    with patch("core.tenant.get_tenant_primary_channel", return_value="whatsapp"), \
         patch("services.reminder_service.send_max_personal_message", return_value={"status": "error", "error": "bridge_down"}):
        ok = send_noshow_client_message(booking, business_type="gladkaya", target_store=local_store)

    assert ok is False


def test_maxbot_noshow_webhook_warns_master_when_client_delivery_fails():
    """Если доставка сообщения клиенту провалилась, мастер получает предупреждение и reminder_sent_noshow не ставится."""
    from core.db.store import get_store

    store = get_store("test")
    prev_ids = store.get_setting("max_admin_chat_ids", "")
    b_id = None
    try:
        store.set_setting("max_admin_chat_ids", "13649703")
        b_id = store.add_booking(
            client_name="Тест Недоставка",
            client_phone="79990001122",
            service_name="Консультация",
            booking_date="2026-12-03",
            booking_time="13:00",
            status="new",
            tenant_id=1,
        )
        client = TestClient(app)
        payload = {
            "update_type": "message_callback",
            "callback": {
                "callback_id": "cb_noshow_fail_1",
                "payload": f"booking_noshow_{b_id}",
                "user": {"id": 13649703, "name": "Татьяна"},
            },
        }
        with patch("services.maxbot_service.send_max_notify_message") as mock_notify, \
             patch("services.reminder_service.send_noshow_client_message", return_value=False), \
             patch("requests.post", return_value=MagicMock(status_code=200)):
            res = client.post("/api/maxbot/notify/webhook", json=payload)

        assert res.status_code == 200
        assert res.json()["action"] == "booking_noshow"
        booking = store.get_booking_by_id(b_id)
        assert booking["status"] == "no_show"
        assert not booking["reminder_sent_noshow"]
        assert "не доставлено" in mock_notify.call_args[0][1]
    finally:
        store.set_setting("max_admin_chat_ids", prev_ids)
        if b_id is not None:
            store.bookings.delete_booking(b_id)
