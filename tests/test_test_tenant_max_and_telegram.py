# -*- coding: utf-8 -*-
"""
Comprehensive integration tests for the isolated `test` tenant:
- Login (`test` / `test2026`), auth check, SQLite isolation (`test.db`)
- Strict Telegram bot & chat_id isolation (no leakage into Gladkaya/Forma)
- Personal MAX Bridge webhook (incoming, outgoing dedup/pause, disconnect alerts, unpause callback)
- Channel-aware campaign & operator message routing (`max_personal`)
- KB, Regulations, and CRM UI pills/modals
"""

import os
import sys
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from main import app
from core.config import (
    get_admin_telegram_chat_ids,
    get_alert_telegram_chat_ids,
    get_telegram_token,
)
from core.db.store import ensure_test_tenant_user, get_store
from scripts.init_test_tenant import init_test_tenant


@pytest.fixture(autouse=True)
def clean_test_db_state():
    """Ensures `test` user & regulations exist and cleans up temporary test rows after each test."""
    init_test_tenant()
    t_store = get_store("test")
    prev_token = t_store.get_setting("telegram_bot_token", "")
    prev_chats = t_store.get_setting("telegram_admin_chat_ids", "504826449")
    prev_max_chats = t_store.get_setting("max_admin_chat_ids", "")
    prev_alerts = t_store.get_setting("max_disconnect_alerts_enabled", "1")
    yield
    t_store.set_setting("telegram_bot_token", prev_token or "")
    t_store.set_setting("telegram_admin_chat_ids", prev_chats or "504826449")
    t_store.set_setting("max_admin_chat_ids", prev_max_chats or "")
    t_store.set_setting("max_disconnect_alerts_enabled", prev_alerts or "1")
    with t_store.db.connect() as conn:
        conn.execute("DELETE FROM bookings")
        conn.execute("DELETE FROM clients")
        conn.execute("DELETE FROM sessions")
        conn.commit()


def _login_test_client() -> TestClient:
    client = TestClient(app)
    res = client.post("/api/auth/login", json={"username": "test", "password": "test2026"})
    assert res.status_code == 200, res.text
    csrf = client.cookies.get("csrf_token")
    if csrf:
        client.headers["X-CSRF-Token"] = csrf
    return client


def test_auth_login_check_and_db_isolation():
    ensure_test_tenant_user()
    client = _login_test_client()

    auth_res = client.get("/api/auth/check")
    assert auth_res.status_code == 200
    auth_data = auth_res.json()
    assert auth_data["authenticated"] is True
    assert auth_data["user"]["username"] == "test"
    assert auth_data["user"]["business_type"] == "test"

    t_store = get_store("test")
    g_store = get_store("gladkaya")

    temp_phone = "79005550177"
    cid = t_store.add_client(name="Александра Тест", phone=temp_phone, source="pytest_test")
    assert cid is not None
    try:
        assert t_store.get_client_by_phone(temp_phone) is not None
        assert g_store.get_client_by_phone(temp_phone) is None
    finally:
        t_store.delete_client(cid)


def test_strict_telegram_bot_and_chat_id_isolation(monkeypatch):
    t_store = get_store("test")
    g_store = get_store("gladkaya")
    t_store.set_setting("telegram_bot_token", "")
    t_store.set_setting("telegram_admin_chat_ids", "")
    t_store.set_setting("max_admin_chat_ids", "")

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "8710398250:GLOBAL_PROD_TOKEN")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN_GLADKAYA", "8710398250:GLADKAYA_PROD_TOKEN")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN_FORMA", "8710398250:FORMA_PROD_TOKEN")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN_TEST", "")
    monkeypatch.setenv("TELEGRAM_ADMIN_CHAT_ID", "504826449,1424993494")
    monkeypatch.setenv("TELEGRAM_ALERT_CHAT_IDS", "504826449,1424993494")
    monkeypatch.setenv("TELEGRAM_ADMIN_CHAT_ID_TEST", "504826449")
    monkeypatch.setenv("TELEGRAM_ALERT_CHAT_IDS_TEST", "504826449")
    monkeypatch.setenv("MAX_ADMIN_USER_IDS_TEST", "")
    monkeypatch.setenv("MAX_ADMIN_CHAT_IDS_TEST", "")

    assert get_telegram_token("test") == ""
    assert get_telegram_token("gladkaya") != ""

    test_admin_ids = [str(x) for x in get_admin_telegram_chat_ids(business_type="test")]
    test_alert_ids = [str(x) for x in get_alert_telegram_chat_ids(business_type="test")]
    assert "1424993494" not in test_admin_ids
    assert "1424993494" not in test_alert_ids
    assert "504826449" in test_admin_ids
    assert "504826449" in test_alert_ids

    from services.telegram_service import notify_admins_telegram

    with patch("services.telegram_service.send_telegram_message") as mock_send:
        skipped = notify_admins_telegram("should skip without token", business_type="test")
        assert skipped == []
        mock_send.assert_not_called()

    t_store.set_setting("telegram_bot_token", "999999:DUMMY_TEST_TOKEN")
    assert get_telegram_token("test") == "999999:DUMMY_TEST_TOKEN"

    fake_resp = MagicMock()
    fake_resp.status_code = 200
    with (
        patch("services.telegram_service.is_test_environment", return_value=False),
        patch("services.telegram_service.requests.post", return_value=fake_resp) as mock_post,
    ):
        sent = notify_admins_telegram("Привет из изолированного теста", business_type="test")
        assert [str(x) for x in sent] == ["504826449"]
        assert mock_post.call_count == 1
        called_url = mock_post.call_args[0][0]
        called_json = mock_post.call_args[1]["json"]
        assert called_url == "https://api.telegram.org/bot999999:DUMMY_TEST_TOKEN/sendMessage"
        assert str(called_json["chat_id"]) == "504826449"

    # Authenticated CRM config endpoints must persist only into test.db
    client = _login_test_client()
    prev_gladkaya_tok = g_store.get_setting("telegram_bot_token", "")
    save_res = client.post(
        "/api/telegram/tenant-config",
        json={"bot_token": "888888:SAVED_VIA_UI_TOKEN", "admin_chat_ids": "504826449"},
    )
    assert save_res.status_code == 200
    assert save_res.json()["business_type"] == "test"
    assert save_res.json()["strict_isolation"] is True
    assert g_store.get_setting("telegram_bot_token", "") == prev_gladkaya_tok

    cfg_res = client.get("/api/telegram/tenant-config")
    assert cfg_res.status_code == 200
    cfg_data = cfg_res.json()
    assert cfg_data["configured"] is True
    assert cfg_data["source"] == "db"
    assert cfg_data["admin_chat_ids"] == ["504826449"]

    with (
        patch("services.telegram_service.is_test_environment", return_value=False),
        patch("services.telegram_service.requests.post", return_value=fake_resp) as mock_test_post,
    ):
        test_btn_res = client.post("/api/telegram/tenant-test")
        assert test_btn_res.status_code == 200
        assert test_btn_res.json()["sent_to"] == ["504826449"]
        assert "888888:SAVED_VIA_UI_TOKEN" in mock_test_post.call_args[0][0]

    wh_res = client.post("/api/telegram/tenant-set-webhook")
    assert wh_res.status_code == 200
    assert wh_res.json()["webhook_url"].endswith("/api/telegram/test/webhook")


def test_max_personal_webhook_pause_unpause_and_alerts():
    t_store = get_store("test")
    client = TestClient(app)

    fake_turn = MagicMock()
    fake_turn.is_handover = False
    fake_turn.status = "ok"
    fake_turn.reply_text = "Здравствуйте! Свободно завтра в 15:00."

    prev_reactivation_only = t_store.get_setting("reactivation_only_mode", "")
    t_store.set_setting("reactivation_only_mode", "0")
    try:
        with (
            patch("api.max_personal.process_dialog_turn", new=AsyncMock(return_value=fake_turn)) as mock_turn,
            patch("api.max_personal.async_send_max_personal_message", new=AsyncMock(return_value={"status": "sent"})) as mock_send,
        ):
            in_res = client.post(
                "/api/max-personal/test/webhook",
                json={
                    "typeWebhook": "incomingMessageReceived",
                    "idMessage": "in-max-1001",
                    "senderData": {
                        "chatId": "79005550111",
                        "senderPhoneNumber": "79005550111",
                        "senderName": "Александра",
                    },
                    "messageData": {
                        "typeMessage": "textMessage",
                        "textMessageData": {"textMessage": "Сколько стоит чистка лица?"},
                    },
                },
            )
            assert in_res.status_code == 200
            assert mock_turn.await_count == 1
            turn_kwargs = mock_turn.call_args.kwargs
            assert turn_kwargs["business_type"] == "test"
            assert turn_kwargs["channel"] == "max_personal"
            assert mock_send.await_count == 1
            assert mock_send.call_args.kwargs["business_type"] == "test"

        # Outgoing own bot message must NOT pause AI
        from services.max_personal_service import register_recent_max_bot_message

        register_recent_max_bot_message("79005550112", "Ответ бота MAX", id_message="bot-own-99")
        own_res = client.post(
            "/api/max-personal/test/webhook",
            json={
                "typeWebhook": "outgoingMessageReceived",
                "idMessage": "bot-own-99",
                "senderData": {"chatId": "79005550112", "senderPhoneNumber": "79005550112"},
                "messageData": {"typeMessage": "textMessage", "textMessageData": {"textMessage": "Ответ бота MAX"}},
            },
        )
        assert own_res.status_code == 200
        assert own_res.json().get("reason") == "bot_own_message"
        assert not t_store.get_session_state("max_personal_79005550112").get("ai_paused")

        # Manual outgoing message from owner phone MUST pause AI and notify only `test` Telegram
        with patch("api.max_personal.notify_admins_telegram", return_value=[504826449]) as mock_notify:
            op_res = client.post(
                "/api/max-personal/test/webhook",
                json={
                    "typeWebhook": "outgoingMessageReceived",
                    "idMessage": "op-manual-101",
                    "senderData": {"chatId": "79005550113", "senderPhoneNumber": "79005550113"},
                    "messageData": {
                        "typeMessage": "textMessage",
                        "textMessageData": {"textMessage": "Добрый день, я ответила вручную!"},
                    },
                },
            )
            assert op_res.status_code == 200
            paused_state = t_store.get_session_state("max_personal_79005550113")
            assert paused_state.get("ai_paused") is True
            assert mock_notify.call_count == 1
            assert mock_notify.call_args.kwargs["business_type"] == "test"
            kb = mock_notify.call_args.kwargs["reply_markup"]["inline_keyboard"]
            assert kb[0][0]["callback_data"].startswith("unpause_maxp_")
    finally:
        t_store.set_setting("reactivation_only_mode", prev_reactivation_only or "")

    # Session disconnect alert fires strictly for business_type="test"
    from services import max_personal_service

    t_store.set_setting("max_disconnect_alerts_test", "1")
    max_personal_service._max_alerts_enabled_cache["test"] = True
    max_personal_service._tenant_max_session_states.pop("test", None)
    with patch("services.telegram_service.broadcast_telegram_alert", return_value=[504826449]) as mock_alert:
        r_ready = client.post(
            "/api/max-personal/test/webhook",
            json={"typeWebhook": "sessionStatusChanged", "status": "READY", "phone": "79005550000"},
        )
        assert r_ready.status_code == 200
        r_disc = client.post(
            "/api/max-personal/test/webhook",
            json={"typeWebhook": "sessionStatusChanged", "status": "DISCONNECTED", "message": "ws closed"},
        )
        assert r_disc.status_code == 200
        assert mock_alert.call_count == 1
        assert mock_alert.call_args.kwargs["business_type"] == "test"
        assert "maxp_check_status_test" in str(mock_alert.call_args.kwargs["reply_markup"])

    # Telegram inline callback `unpause_maxp_<id>` clears pause and triggers MAX reply
    from api.telegram import process_telegram_callback_bg

    t_store.save_session_state(
        "max_personal_79005550114",
        {"ai_paused": True, "session_active": True, "max_chat_id": "79005550114", "client_name": "Александра"},
    )
    cb_payload = {
        "id": "cb-maxp-1",
        "data": "unpause_maxp_79005550114",
        "message": {
            "chat": {"id": 504826449},
            "message_id": 77,
            "text": "Пауза",
        },
    }
    with (
        patch("api.max_personal.trigger_max_personal_reply", new=AsyncMock()) as mock_trigger,
        patch("api.telegram.answer_callback_query"),
        patch("api.telegram.edit_telegram_message_text"),
    ):
        process_telegram_callback_bg("test", cb_payload)
        assert t_store.get_session_state("max_personal_79005550114").get("ai_paused") is False
        assert mock_trigger.await_count == 1
        assert mock_trigger.call_args.args[0] == "79005550114"
        assert mock_trigger.call_args.kwargs["business_type"] == "test"


def test_campaign_and_operator_channel_routing_for_test():
    from services.campaign_manager import _filter_campaign_clients, _run_campaign_thread
    from services.reactivation_service import send_operator_message

    sample_clients = {
        "79005550199": {"name": "Тест Александра", "phone": "79005550199"},
        "79005550198": {"name": "Тест", "phone": "79005550198"},
    }
    test_filtered = _filter_campaign_clients(sample_clients, business_type="test")
    assert len(test_filtered) == 2

    gladkaya_filtered = _filter_campaign_clients(sample_clients, business_type="gladkaya")
    assert [c["phone"] for c in gladkaya_filtered] == ["79005550199"]

    with (
        patch("services.campaign_manager.load_salon_clients", return_value=[{"name": "Тест Александра", "phone": "79005550199"}]),
        patch("services.maxbot_service.send_maxbot_message", return_value={"status": "sent"}) as mock_max_send,
        patch("services.max_personal_service.send_max_personal_message", return_value={"status": "sent"}) as mock_maxp_send,
        patch("services.whatsapp_service.send_whatsapp_message") as mock_wa_send,
        patch("services.campaign_manager.time.sleep"),
    ):
        _run_campaign_thread(
            prompt="Привет, {имя}!",
            delay_sec=0.0,
            limit=5,
            business_type="test",
            raw_mode=True,
        )
        assert (mock_max_send.call_count + mock_maxp_send.call_count) == 1
        mock_wa_send.assert_not_called()

    with (
        patch("services.maxbot_service.send_maxbot_message", return_value={"status": "sent"}) as mock_op_max,
        patch("services.max_personal_service.send_max_personal_message", return_value={"status": "sent"}) as mock_op_maxp,
        patch("services.whatsapp_service.send_whatsapp_message") as mock_op_wa,
        patch("services.telegram_service.notify_admins_telegram", return_value=[]),
    ):
        msgs = send_operator_message("79005550199", "Сообщение мастера в MAX", "test")
        assert len(msgs) >= 1
        assert (mock_op_max.call_count + mock_op_maxp.call_count) == 1
        mock_op_wa.assert_not_called()


def test_kb_regulations_and_crm_ui_smoke():
    client = _login_test_client()

    kb_files = client.get("/api/kb/files?business_type=test")
    assert kb_files.status_code == 200
    filenames = [item["filename"] for item in kb_files.json()]
    assert "test.md" in filenames
    assert "01_cosmetologist_template.txt" in filenames

    regs = client.get("/api/kb/regulations?business_type=test")
    assert regs.status_code == 200
    reg_list = regs.json()
    assert len(reg_list) >= 2
    assert all(r["business_type"] == "test" for r in reg_list)
    assert all(r["category"] in ("prohibition", "booking", "promo") for r in reg_list)

    crm_page = client.get("/crm")
    assert crm_page.status_code == 200
    assert "no-store" in crm_page.headers.get("cache-control", "")
    html = crm_page.text
    for marker in (
        "max-status-pill",
        "maxbot-pill",
        "maxbot-alerts-pill",
        "tg-bot-pill",
        "maxPersonalModal",
        "tenantMaxBotModal",
        "tenantTelegramModal",
        "max_personal_modal.js",
        'id="nav-title-analytics"',
    ):
        assert marker in html

    css_path = os.path.join(PROJECT_ROOT, "static", "css", "crm_base.css")
    with open(css_path, "r", encoding="utf-8") as f:
        css_text = f.read()
    for must_have in (
        "body.tenant-test #nav-title-analytics",
        "body.tenant-test #wa-status-pill",
        "body.tenant-test #bd_wa_link",
    ):
        assert must_have in css_text
    for must_not_hide in (
        "body.tenant-test #nav-bookings",
        "body.tenant-test #section-bookings",
        "body.tenant-test #btn-top-new-booking",
        "body.tenant-test #nav-catalog",
        "body.tenant-test #section-catalog",
    ):
        assert must_not_hide not in css_text


def test_whatsapp_status_blocked_and_bookings_isolated_for_test():
    client = _login_test_client()

    # Even when querying business_type=gladkaya directly, an authenticated `test` session
    # must NEVER receive Gladkaya's WhatsApp status/phone.
    wa_res = client.get("/api/whatsapp/status?business_type=gladkaya")
    assert wa_res.status_code == 200
    wa_data = wa_res.json()
    assert wa_data["status"] == "DISABLED"
    assert wa_data["authenticated"] is False
    assert wa_data["phone"] is None
    assert wa_data["channel"] in ("max_personal", "maxbot")

    # Bookings are visible & completely isolated in test.db
    initial_bookings = client.get("/api/bookings")
    assert initial_bookings.status_code == 200
    assert initial_bookings.json() == []
    # Ensure foreign Gladkaya clients are strictly NOT present in test bookings
    assert not any(b.get("client_name") in ("Любовь Денисова", "Яна Колдомасова") for b in initial_bookings.json())

    # Catalog services for test tenant must return Alexandra's procedures and 0 Gladkaya services
    services_res = client.get("/api/services")
    assert services_res.status_code == 200
    services_data = services_res.json()
    assert len(services_data) >= 23
    assert all(s.get("business_type") == "test" for s in services_data)
    service_names = [s.get("name") for s in services_data]
    assert "Комбинированная чистка лица на космецевтике Gigi" in service_names
    assert "Желтый (ретиноловый) пилинг срединный" in service_names
    assert "Увеличение губ (препарат Корея)" in service_names

    future_date = (datetime.now() + timedelta(days=3)).strftime("%Y-%m-%d")
    create_res = client.post(
        "/api/bookings",
        json={
            "client_name": "Александра Репетиция",
            "client_phone": "79005550155",
            "service_name": "Ультразвуковая чистка",
            "booking_date": future_date,
            "booking_time": "14:00",
            "amount": 3500.0,
            "source": "max_personal",
        },
    )
    assert create_res.status_code == 200
    booking_id = create_res.json()["booking_id"]

    t_bookings = client.get("/api/bookings").json()
    assert any(b["id"] == booking_id for b in t_bookings)

    g_bookings = get_store("gladkaya").get_all_bookings()
    assert not any(b.get("client_phone") == "79005550155" for b in g_bookings)

    del_res = client.delete(f"/api/bookings/{booking_id}")
    assert del_res.status_code == 200


def test_maxbot_bot_started_event_and_personal_addressing():
    """
    Проверяет:
    1. Событие `bot_started` (нажатие кнопки «Начать» в MAX) корректно очищает сессию и шлет welcome message с is_user=True
    2. Событие `message_created` из личного диалога (chat_type='dialog') шлет ответ строго на user_id с is_user=True
    """
    t_store = get_store("test")
    client = TestClient(app)

    # 1. bot_started
    with patch("api.maxbot.send_maxbot_message") as mock_send_welcome:
        res_start = client.post(
            "/api/maxbot/test/webhook",
            json={
                "update_type": "bot_started",
                "chat_id": 99887766,
                "user_id": 99887766,
                "user": {
                    "user_id": 99887766,
                    "first_name": "Екатерина",
                    "username": "katya_test",
                },
            },
        )
        assert res_start.status_code == 200
        assert mock_send_welcome.call_count == 1
        args, kwargs = mock_send_welcome.call_args
        assert args[0] == "99887766"
        assert kwargs.get("business_type") == "test"
        assert kwargs.get("is_user") is True
        st = t_store.get_session_state("maxbot_99887766")
        assert st.get("session_active") is True
        assert st.get("maxbot_is_user") is True

    # 2. 1-on-1 dialogue message_created
    fake_turn = MagicMock()
    fake_turn.is_handover = False
    fake_turn.status = "ok"
    fake_turn.reply_text = "Конечно, пилинг стоит 3 800 ₽ по акции!"

    with (
        patch("api.maxbot.process_dialog_turn", new=AsyncMock(return_value=fake_turn)) as mock_turn,
        patch("api.maxbot.send_maxbot_message") as mock_reply,
    ):
        res_msg = client.post(
            "/api/maxbot/test/webhook",
            json={
                "update_type": "message_created",
                "message": {
                    "sender": {
                        "user_id": 99887766,
                        "first_name": "Екатерина",
                    },
                    "recipient": {
                        "chat_type": "dialog",
                    },
                    "body": {
                        "mid": "mid-katya-101",
                        "text": "Сколько стоит пилинг?",
                    },
                },
            },
        )
        assert res_msg.status_code == 200
        assert mock_turn.await_count == 1
        assert mock_reply.call_count == 1
        r_args, r_kwargs = mock_reply.call_args
        assert r_args[0] == "99887766"
        assert r_args[1] == "Конечно, пилинг стоит 3 800 ₽ по акции!"
        assert r_kwargs.get("is_user") is True
        assert r_kwargs.get("business_type") == "test"


def test_maxbot_service_user_id_fallback_logic():
    """
    Проверяет, что send_maxbot_message при 404 на одном параметре адресации
    автоматически переключается на альтернативный параметр (user_id <-> chat_id).
    """
    from services.maxbot_service import send_maxbot_message

    t_store = get_store("test")
    t_store.set_setting("maxbot_token", "LIVE_TOKEN_FOR_UNIT_TEST")

    mock_resp_404 = MagicMock()
    mock_resp_404.status_code = 404
    mock_resp_404.text = '{"code":"error.not.found","message":"chat.not.found"}'

    mock_resp_200 = MagicMock()
    mock_resp_200.status_code = 200
    mock_resp_200.text = '{"success":true}'

    with (
        patch("services.maxbot_service.is_test_environment", return_value=False),
        patch("services.maxbot_service.requests.post", side_effect=[mock_resp_404, mock_resp_200]) as mock_post,
    ):
        # When is_user=False, starts with chat_id, gets 404, falls back to user_id
        res = send_maxbot_message("12345678", "Привет!", business_type="test", is_user=False)
        assert res["status"] == "sent"
        assert res["param"] == "user_id=12345678"
        assert mock_post.call_count == 2
        first_url = mock_post.call_args_list[0][0][0]
        second_url = mock_post.call_args_list[1][0][0]
        assert "chat_id=12345678" in first_url
        assert "user_id=12345678" in second_url


def test_maxbot_tenant_set_webhook_endpoint_and_auto_registration():
    """
    Проверяет эндпоинт /api/maxbot/tenant-set-webhook и авто-привязку вебхука
    при сохранении настроек в /api/maxbot/tenant-config.
    """
    client = _login_test_client()

    # Проверка ручной привязки вебхука
    wh_res = client.post("/api/maxbot/tenant-set-webhook")
    assert wh_res.status_code == 200
    wh_data = wh_res.json()
    assert wh_data["status"] == "success"
    assert wh_data["business_type"] == "test"
    assert wh_data["webhook_url"].endswith("/api/maxbot/test/webhook")

    # Проверка сохранения настроек с авто-привязкой вебхука
    save_res = client.post(
        "/api/maxbot/tenant-config",
        json={"bot_token": "f9LHodD0cOKwIBggkMFSFOnRnOdY3RCQwEe7ofTO_vM5B0I8hWzjBANIBywOBcF7JYQimXBHXjaZwn9pba-N", "bot_name": "se15084870_bot"},
    )
    assert save_res.status_code == 200
    save_data = save_res.json()
    assert save_data["configured"] is True
    assert save_data["bot_name"] == "se15084870_bot"
    assert save_data["webhook_url"].endswith("/api/maxbot/test/webhook")
    assert save_data.get("webhook_registration", {}).get("status") == "success"


def test_maxbot_tenant_config_alerts_toggle_and_test_endpoint():
    """
    Проверяет:
    1. GET /api/maxbot/tenant-config возвращает admin_chat_ids, notify_bot_name и alerts_enabled
    2. POST /api/maxbot/tenant-toggle-alerts переключает статус оповещений о ненастроенном боте
    3. POST /api/maxbot/tenant-config сохраняет admin_chat_ids и alerts_enabled в test.db
    4. POST /api/maxbot/tenant-test отправляет тестовое уведомление в MAX
    5. UI-конфиг тенанта test содержит show_telegram_settings=False и show_maxbot_settings=True
    """
    client = _login_test_client()
    t_store = get_store("test")
    t_store.set_setting("maxbot_alerts_enabled", "1")

    # 1. Проверяем начальное состояние конфигурации MAX-бота
    cfg_res = client.get("/api/maxbot/tenant-config")
    assert cfg_res.status_code == 200
    cfg_data = cfg_res.json()
    assert cfg_data["business_type"] == "test"
    assert "alerts_enabled" in cfg_data
    assert "notify_bot_name" in cfg_data

    # 2. Переключаем алерт о ненастроенном боте в выключенное состояние
    toggle_res1 = client.post("/api/maxbot/tenant-toggle-alerts")
    assert toggle_res1.status_code == 200
    assert toggle_res1.json()["alerts_enabled"] is False
    assert t_store.get_setting("maxbot_alerts_enabled") == "0"

    # Переключаем обратно во включенное состояние
    toggle_res2 = client.post("/api/maxbot/tenant-toggle-alerts")
    assert toggle_res2.status_code == 200
    assert toggle_res2.json()["alerts_enabled"] is True
    assert t_store.get_setting("maxbot_alerts_enabled") == "1"

    # 3. Сохраняем admin_chat_ids и отключаем оповещение
    save_res = client.post(
        "/api/maxbot/tenant-config",
        json={
            "admin_chat_ids": "99887766, 11223344",
            "alerts_enabled": False,
        },
    )
    assert save_res.status_code == 200
    save_data = save_res.json()
    assert save_data["admin_chat_ids"] == ["99887766", "11223344"]
    assert save_data["alerts_enabled"] is False
    assert t_store.get_setting("max_admin_chat_ids") == "99887766, 11223344"

    # 4. Проверяем тестовое сообщение
    with patch("services.maxbot_service.notify_admins_max", return_value=["99887766"]) as mock_notify:
        test_res = client.post("/api/maxbot/tenant-test")
        assert test_res.status_code == 200
        assert test_res.json()["status"] == "success"
        assert test_res.json()["sent_to"] == ["99887766"]
        assert mock_notify.call_count == 1
        assert mock_notify.call_args.kwargs["business_type"] == "test"

    # 5. Проверяем /api/auth/check: show_telegram_settings=False, show_maxbot_settings=True
    auth_res = client.get("/api/auth/check")
    assert auth_res.status_code == 200
    ui_cfg = auth_res.json()["user"]["ui_config"]
    assert ui_cfg["show_telegram_settings"] is False
    assert ui_cfg["show_maxbot_settings"] is True


def test_test_tenant_max_admin_notification_routing():
    """
    Проверяет, что при инициализации test тенанта корректно заполняется max_admin_chat_ids
    и вызов notify_admins_telegram успешно доставляет операционное оповещение в MAX (даже без отдельного бота TG).
    """
    t_store = get_store("test")
    t_store.set_setting("max_admin_chat_ids", "")
    
    # Инициализация должна проставить дефолтный ID мастера в MAX
    init_test_tenant()
    assert t_store.get_setting("max_admin_chat_ids") == "13649703"
    
    from core.config import get_admin_max_chat_ids
    assert "13649703" in get_admin_max_chat_ids("test")

    from services.telegram_service import notify_admins_telegram
    with patch("services.maxbot_service.send_max_notify_message", return_value={"status": "sent", "chat_id": "13649703"}) as mock_send_max:
        sent = notify_admins_telegram("🛍 Новая запись в CRM (#1001)!", business_type="test")
        assert "13649703" in sent
        assert mock_send_max.call_count == 1
        assert mock_send_max.call_args.kwargs["chat_id"] == "13649703"



