# -*- coding: utf-8 -*-
"""
Tests for MAX Shared Admin Notification Bot (se15084870_1_bot):
- get_admin_max_chat_ids and notify_admins_max routing
- notify_admins_telegram omni-channel dispatch to MAX
- /api/maxbot/notify/webhook:
  - /start [tenant] automatic master binding
  - /unpause automatic unpause & reply triggering
"""

import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from fastapi.testclient import TestClient

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from main import app
from core.config import get_admin_max_chat_ids, get_max_notify_token
from core.db.store import get_store
from services.maxbot_service import notify_admins_max, send_max_notify_message
from services.telegram_service import notify_admins_telegram


def test_get_admin_max_chat_ids():
    store = get_store("test")
    prev_ids = store.get_setting("max_admin_chat_ids", "")
    try:
        store.set_setting("max_admin_chat_ids", "123456, 789012")
        ids = get_admin_max_chat_ids("test")
        assert "123456" in ids
        assert "789012" in ids
    finally:
        store.set_setting("max_admin_chat_ids", prev_ids)


def test_notify_admins_max_and_telegram_omnichannel():
    store = get_store("test")
    prev_ids = store.get_setting("max_admin_chat_ids", "")
    store.set_setting("max_admin_chat_ids", "555111")
    try:
        with patch("services.maxbot_service.send_max_notify_message", return_value={"status": "sent", "chat_id": "555111"}) as mock_send:
            sent = notify_admins_max("Тестовый алерт", business_type="test")
            assert sent == ["555111"]
            assert mock_send.call_count == 1
            assert mock_send.call_args.kwargs["chat_id"] == "555111"

        # notify_admins_telegram should also dispatch to MAX
        with patch("services.maxbot_service.send_max_notify_message", return_value={"status": "sent", "chat_id": "555111"}) as mock_send_tg:
            sent_all = notify_admins_telegram("Алерт через обертку", business_type="test")
            assert "555111" in sent_all
            assert mock_send_tg.call_count == 1
    finally:
        store.set_setting("max_admin_chat_ids", prev_ids)


def test_max_notify_webhook_start_and_unpause():
    from core.security import create_max_notify_bind_token

    client = TestClient(app)
    store = get_store("test")
    prev_ids = store.get_setting("max_admin_chat_ids", "")
    session_id = "tg_test_112233"

    try:
        # 1. /start <signed_bind_token> binds user_id to test tenant
        bind_token = create_max_notify_bind_token("test")
        with patch("services.maxbot_service.send_max_notify_message") as mock_welcome:
            payload_start = {
                "chat": {"id": "999888"},
                "from": {"id": "999888", "display_name": "Александра"},
                "text": f"/start {bind_token}",
            }
            res_start = client.post("/api/maxbot/notify/webhook", json=payload_start)
            assert res_start.status_code == 200
            data_start = res_start.json()
            assert data_start["action"] == "bound_tenant"
            assert data_start["tenant"] == "test"
            assert "999888" in store.get_setting("max_admin_chat_ids", "")
            assert mock_welcome.call_count == 1

        # 2. Prepare a paused session in test tenant
        store.save_session_state(session_id, {"ai_paused": True, "session_active": True})
        assert store.get_session_state(session_id).get("ai_paused") is True

        # 3. /unpause unpauses the session and triggers reply
        with patch("services.maxbot_service.send_max_notify_message") as mock_confirm, \
             patch("api.telegram.trigger_telegram_reply", new=AsyncMock()) as mock_trigger:
            payload_unpause = {
                "chat": {"id": "999888"},
                "from": {"id": "999888", "display_name": "Александра"},
                "text": "/unpause",
            }
            res_unpause = client.post("/api/maxbot/notify/webhook", json=payload_unpause)
            assert res_unpause.status_code == 200
            data_unpause = res_unpause.json()
            assert data_unpause["action"] == "unpaused"
            assert store.get_session_state(session_id).get("ai_paused") is False
            assert mock_confirm.call_count == 1
            assert mock_trigger.await_count == 1
    finally:
        store.set_setting("max_admin_chat_ids", prev_ids)


def test_max_notify_webhook_message_callback_with_message_body_text():
    client = TestClient(app)
    store = get_store("test")
    prev_ids = store.get_setting("max_admin_chat_ids", "")
    session_id = "maxbot_13649703"
    try:
        store.set_setting("max_admin_chat_ids", "13649703")
        store.save_session_state(session_id, {"ai_paused": True, "session_active": True})
        assert store.get_session_state(session_id).get("ai_paused") is True

        # Имитируем реальный webhook от MAX Bot API при клике по инлайн-кнопке:
        # update_type=message_callback, есть message.body.text (исходный текст алерта)
        # и callback.payload с unpause_max_13649703
        payload_callback = {
            "update_type": "message_callback",
            "timestamp": 1795616947000,
            "callback": {
                "callback_id": "cb_test_99",
                "payload": "unpause_max_13649703",
                "user": {
                    "user_id": 13649703,
                    "name": "Владимир"
                }
            },
            "message": {
                "body": {
                    "text": "🔔 ВНИМАНИЕ! ИИ передал диалог администратору (MAXBOT)!\n\nКонтекст диалога..."
                }
            }
        }

        with patch("services.maxbot_service.send_max_notify_message") as mock_confirm, \
             patch("api.maxbot.trigger_maxbot_reply", new=AsyncMock()) as mock_trigger, \
             patch("requests.post") as mock_ans:
            mock_ans.return_value = MagicMock(status_code=200)

            res = client.post("/api/maxbot/notify/webhook", json=payload_callback)
            assert res.status_code == 200
            data = res.json()
            assert data["action"] == "unpaused"
            # Проверяем, что сессия успешно снята с паузы!
            assert store.get_session_state(session_id).get("ai_paused") is False
            assert mock_confirm.call_count == 1
            assert mock_trigger.await_count == 1
    finally:
        store.set_setting("max_admin_chat_ids", prev_ids)


@pytest.mark.asyncio
async def test_trigger_maxbot_reply_returns_unpaused_idle_after_handover():
    from api.maxbot import trigger_maxbot_reply
    store = get_store("test")
    session_id = "maxbot_test_unpause_idle"
    # Диалог, где бот перевел на человека
    history = [
        {"role": "user", "text": "Позови Александру"},
        {"role": "assistant", "text": "Конечно, передаю ваш диалог Александре. Она свяжется с вами в ближайшее время!"}
    ]
    store.save_session_messages(session_id, history)
    store.save_session_state(session_id, {"ai_paused": False, "client_name": "Анна"})

    with patch("api.maxbot.maxbot_webhook_inner") as mock_webhook:
        res = await trigger_maxbot_reply(chat_id="test_unpause_idle", business_type="test")
        assert res == {"status": "ok", "action": "unpaused_idle"}
        # Убеждаемся, что бот НЕ отправлял клиенту повторное дублирующее сообщение!
        assert mock_webhook.call_count == 0


def test_max_notify_webhook_booking_done_and_noshow():
    client = TestClient(app)
    store = get_store("test")
    b_id = None
    b_id2 = None

    try:
        # 1. Создаем тестовую запись (синтетические данные, без реальных ПДн)
        b_id = store.add_booking(
            client_name="Тест Клиент В",
            client_phone="79990005566",
            service_name="Желтый (ретиноевый) пилинг",
            booking_date="2026-11-25",
            booking_time="17:30",
            status="new",
            tenant_id=1
        )

        # Привязываем мастера 13649703 к тенанту test
        store.set_setting("max_admin_chat_ids", "13649703")

        # 2. Клик мастера по кнопке [✅ Визит состоялся]: callback booking_done_{b_id}
        payload_done = {
            "update_type": "message_callback",
            "callback": {
                "callback_id": "cb_done_1",
                "payload": f"booking_done_{b_id}",
                "user": {"id": 13649703, "name": "Татьяна"}
            }
        }

        with patch("services.maxbot_service.send_max_notify_message") as mock_notify, \
             patch("requests.post") as mock_ans:
            mock_ans.return_value = MagicMock(status_code=200)

            res_done = client.post("/api/maxbot/notify/webhook", json=payload_done)
            assert res_done.status_code == 200
            data_done = res_done.json()
            assert data_done["action"] == "booking_completed"
            assert data_done["booking_id"] == b_id

            # Проверяем, что в БД статус записи изменился на completed!
            booking = store.get_booking_by_id(b_id)
            assert booking["status"] == "completed"
            assert mock_notify.call_count == 1
            assert "Визит подтвержден" in mock_notify.call_args[0][1]

            # Идемпотентность: повторный клик booking_done не должен слать повторных уведомлений
            payload_done_dup = {
                "update_type": "message_callback",
                "callback": {
                    "callback_id": "cb_done_2",
                    "payload": f"booking_done_{b_id}",
                    "user": {"id": 13649703, "name": "Татьяна"}
                }
            }
            res_done_dup = client.post("/api/maxbot/notify/webhook", json=payload_done_dup)
            assert res_done_dup.status_code == 200
            assert res_done_dup.json()["action"] == "already_completed"
            assert mock_notify.call_count == 1

        # 3. Тестируем клик по кнопке [❌ Не пришел]: callback booking_noshow_{b_id2}
        b_id2 = store.add_booking(
            client_name="Марина",
            client_phone="79991112233",
            service_name="Уход",
            booking_date="2026-11-25",
            booking_time="18:00",
            status="new",
            tenant_id=1
        )

        payload_noshow = {
            "update_type": "message_callback",
            "callback": {
                "callback_id": "cb_noshow_1",
                "payload": f"booking_noshow_{b_id2}",
                "user": {"id": 13649703, "name": "Татьяна"}
            }
        }

        with patch("services.maxbot_service.send_max_notify_message") as mock_notify, \
             patch("services.reminder_service.send_noshow_client_message", return_value=True) as mock_client_msg, \
             patch("requests.post") as mock_ans:
            mock_ans.return_value = MagicMock(status_code=200)

            res_noshow = client.post("/api/maxbot/notify/webhook", json=payload_noshow)
            assert res_noshow.status_code == 200
            data_noshow = res_noshow.json()
            assert data_noshow["action"] == "booking_noshow"
            assert data_noshow["booking_id"] == b_id2

            # Проверяем, что в БД статус записи изменился на no_show и отправлено сообщение клиенту
            booking2 = store.get_booking_by_id(b_id2)
            assert booking2["status"] == "no_show"
            assert booking2["reminder_sent_noshow"] == 1
            assert mock_client_msg.call_count == 1
            assert mock_notify.call_count == 1
            assert "Неявка зафиксирована" in mock_notify.call_args[0][1]

            # 4. Проверяем полную идемпотентность: повторный клик или ретрай вебхука НЕ должен
            # слать повторные сообщения ни клиенту, ни мастеру в notifier!
            payload_noshow_dup = {
                "update_type": "message_callback",
                "callback": {
                    "callback_id": "cb_noshow_2",
                    "payload": f"booking_noshow_{b_id2}",
                    "user": {"id": 13649703, "name": "Татьяна"}
                }
            }
            res_noshow_dup = client.post("/api/maxbot/notify/webhook", json=payload_noshow_dup)
            assert res_noshow_dup.status_code == 200
            data_dup = res_noshow_dup.json()
            assert data_dup["action"] == "already_noshow"
            # call_count по-прежнему строго 1 (никаких дубликатов клиенту и в notifier)!
            assert mock_client_msg.call_count == 1
            assert mock_notify.call_count == 1

            # 5. Проверяем, что в answers передается text, а не message (не создается лишний пузырь сообщения в чате)
            ans_calls = [c for c in mock_ans.call_args_list if len(c.args) > 0 and "answers?callback_id=" in str(c.args[0])]
            for c in ans_calls:
                kwargs = c.kwargs or {}
                json_body = kwargs.get("json") or {}
                assert "message" not in json_body, "Ответ на callback_id не должен содержать поле message, иначе дублируется сообщение в чате"
                assert "text" in json_body
    finally:
        if b_id is not None:
            store.bookings.delete_booking(b_id)
        if b_id2 is not None:
            store.bookings.delete_booking(b_id2)


def test_max_notify_webhook_unpause_multi_tenant_targets_paused_tenant():
    """
    Регрессионный тест: если мастер привязан к нескольким тенантам (gladkaya и test),
    нажатие кнопки '▶️ Включить ИИ обратно' (unpause_maxp_<phone>) в [test]
    должно снимать паузу именно в тенанте test, а не глотаться в gladkaya.
    """
    client = TestClient(app)
    store_gladkaya = get_store("gladkaya")
    store_test = get_store("test")
    prev_gladkaya_ids = store_gladkaya.get_setting("max_admin_chat_ids", "")
    prev_test_ids = store_test.get_setting("max_admin_chat_ids", "")
    session_id = "max_personal_79001312982"

    try:
        store_gladkaya.set_setting("max_admin_chat_ids", "13649703")
        store_test.set_setting("max_admin_chat_ids", "13649703")
        store_test.save_session_state(session_id, {"ai_paused": True, "session_active": True, "client_name": "Владимир"})

        # Кейс 1: реальный callback с подсказкой [test] в тексте сообщения
        payload_with_hint = {
            "update_type": "message_callback",
            "callback": {
                "callback_id": "cb_multi_1",
                "payload": "unpause_maxp_79001312982",
                "user": {"user_id": 13649703, "name": "Владимир"},
            },
            "message": {
                "body": {
                    "text": "⚠️ ИИ отключен для клиента в личном MAX! [test]\n\n👤 Клиент: Владимир"
                }
            },
        }

        with patch("services.maxbot_service.send_max_notify_message") as mock_confirm, \
             patch("api.max_personal.trigger_max_personal_reply", new=AsyncMock()) as mock_trigger, \
             patch("requests.post") as mock_ans:
            mock_ans.return_value = MagicMock(status_code=200)
            res = client.post("/api/maxbot/notify/webhook", json=payload_with_hint)
            assert res.status_code == 200
            assert res.json()["action"] == "unpaused"
            assert store_test.get_session_state(session_id).get("ai_paused") is False
            assert mock_trigger.await_count == 1
            assert mock_trigger.await_args.kwargs.get("business_type") == "test"
            assert mock_confirm.call_count == 1

        # Кейс 2: граничный — без текста исходного сообщения (без [test] в body.text)
        store_test.save_session_state(session_id, {"ai_paused": True, "session_active": True, "client_name": "Владимир"})
        payload_no_hint = {
            "update_type": "message_callback",
            "callback": {
                "callback_id": "cb_multi_2",
                "payload": "unpause_maxp_79001312982",
                "user": {"user_id": 13649703, "name": "Владимир"},
            },
        }
        with patch("services.channel_pause_service._unpause_last_ts", {}), \
             patch("services.maxbot_service.send_max_notify_message"), \
             patch("api.max_personal.trigger_max_personal_reply", new=AsyncMock()) as mock_trigger2, \
             patch("requests.post") as mock_ans:
            mock_ans.return_value = MagicMock(status_code=200)
            res2 = client.post("/api/maxbot/notify/webhook", json=payload_no_hint)
            assert res2.status_code == 200
            assert res2.json()["action"] == "unpaused"
            assert store_test.get_session_state(session_id).get("ai_paused") is False
            assert mock_trigger2.await_args.kwargs.get("business_type") == "test"

        # Кейс 3: негативный — неавторизованный пользователь не может снять паузу
        payload_unauth = {
            "update_type": "message_callback",
            "callback": {
                "callback_id": "cb_multi_unauth",
                "payload": "unpause_maxp_79001312982",
                "user": {"user_id": 999999999, "name": "Чужак"},
            },
        }
        with patch("requests.post") as mock_ans:
            mock_ans.return_value = MagicMock(status_code=200)
            res3 = client.post("/api/maxbot/notify/webhook", json=payload_unauth)
            assert res3.status_code == 200
            assert res3.json()["status"] == "forbidden"
    finally:
        store_gladkaya.set_setting("max_admin_chat_ids", prev_gladkaya_ids)
        store_test.set_setting("max_admin_chat_ids", prev_test_ids)
        store_test.save_session_state(session_id, {"ai_paused": False})


@pytest.mark.asyncio
async def test_register_max_notify_webhook_cleans_stale_subscriptions(monkeypatch):
    """
    Регрессионный тест: register_max_notify_webhook должен удалять устаревшие подписки
    (которые могли остаться без secret или со старым доменом), прежде чем регистрировать актуальную.
    """
    from api.maxbot import register_max_notify_webhook

    monkeypatch.setenv("MAXBOT_WEBHOOK_SECRET", "test_secret_123")
    calls = []

    class FakeResponse:
        def __init__(self, status_code=200, data=None):
            self.status_code = status_code
            self._data = data or {}
            self.text = str(self._data)

        def json(self):
            return self._data

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def get(self, url, headers=None):
            calls.append(("GET", url, None))
            return FakeResponse(
                200,
                {
                    "subscriptions": [
                        {"url": "https://old-host.example/api/maxbot/notify/webhook"},
                        {"url": "https://aida-platform.ru/api/maxbot/notify/webhook"},
                    ]
                },
            )

        async def delete(self, url, params=None, headers=None):
            calls.append(("DELETE", url, params))
            return FakeResponse(200, {"success": True})

        async def post(self, url, json=None, headers=None):
            calls.append(("POST", url, json))
            return FakeResponse(200, {"success": True})

    with patch("core.config.get_max_notify_token", return_value="notify_tok_test"), \
         patch("core.config.APP_PUBLIC_URL", "https://aida-platform.ru"), \
         patch("httpx.AsyncClient", FakeAsyncClient):
        await register_max_notify_webhook()

    delete_urls = [c[2]["url"] for c in calls if c[0] == "DELETE" and c[2]]
    post_calls = [c for c in calls if c[0] == "POST"]
    assert "https://old-host.example/api/maxbot/notify/webhook" in delete_urls
    assert "https://aida-platform.ru/api/maxbot/notify/webhook" in delete_urls
    assert len(post_calls) == 1
    assert post_calls[0][2]["secret"] == "test_secret_123"
    assert "message_callback" in post_calls[0][2]["update_types"]


def test_max_notify_webhook_bot_started_deep_link_and_missing_token():
    """
    Регрессионный тест: нажатие кнопки «Начать» (update_type=bot_started) в боте-секретаре MAX:
    1) С payload=<bind_token> (диплинк ?start=bind_...) — привязывает user_id (приоритет над chat_id) и шлёт приветствие.
    2) Без payload (просто нажали «Начать») — не глотается молча с no_user_id, а отвечает инструкцией с /start bind_...
    3) Повторное использование того же bind_token через bot_started — отклоняется как bind_token_already_used;
       top-level user_id без вложенного объекта user — тоже корректно привязывается.
    """
    from core.security import create_max_notify_bind_token

    client = TestClient(app)
    store = get_store("test")
    prev_ids = store.get_setting("max_admin_chat_ids", "")
    prev_nonces = store.get_setting("max_notify_used_bind_nonces", "{}")

    try:
        store.set_setting("max_admin_chat_ids", "")
        bind_token = create_max_notify_bind_token("test")
        assert len(bind_token) <= 80, f"MAX deep-link payload limit is 128 chars, got {len(bind_token)}"

        # 1. Реальный кейс: нажатие «Начать» по диплинку ?start=bind_...
        payload_bot_started_bind = {
            "update_type": "bot_started",
            "timestamp": 1795617000000,
            "chat_id": 999000,
            "user": {
                "user_id": 777888,
                "first_name": "Александра",
                "name": "Александра",
            },
            "payload": bind_token,
        }
        with patch("services.maxbot_service.send_max_notify_message") as mock_send:
            res = client.post("/api/maxbot/notify/webhook", json=payload_bot_started_bind)
            assert res.status_code == 200
            data = res.json()
            assert data["status"] == "ok"
            assert data["action"] == "bound_tenant"
            assert data["tenant"] == "test"
            assert str(data["user_id"]) == "777888"
            assert "777888" in store.get_setting("max_admin_chat_ids", "")
            assert mock_send.call_count == 1
            assert str(mock_send.call_args.args[0]) == "777888"
            assert "Александра" in mock_send.call_args.args[1]

        # 2. Негативный кейс: нажатие «Начать» без payload (просто зашли в бота)
        payload_bot_started_empty = {
            "update_type": "bot_started",
            "timestamp": 1795617001000,
            "chat_id": 999001,
            "user": {
                "user_id": 777889,
                "first_name": "Александра",
            },
        }
        with patch("services.maxbot_service.send_max_notify_message") as mock_send_err:
            res_empty = client.post("/api/maxbot/notify/webhook", json=payload_bot_started_empty)
            assert res_empty.status_code == 200
            data_empty = res_empty.json()
            assert data_empty["status"] == "forbidden"
            assert data_empty["reason"] == "invalid_or_missing_bind_token"
            assert mock_send_err.call_count == 1
            assert str(mock_send_err.call_args.args[0]) == "777889"
            assert "/start bind_" in mock_send_err.call_args.args[1]

        # 3. Граничный кейс: повторный bot_started с тем же токеном + top-level user_id с новым токеном
        with patch("services.maxbot_service.send_max_notify_message") as mock_send_dup:
            res_dup = client.post("/api/maxbot/notify/webhook", json=payload_bot_started_bind)
            assert res_dup.status_code == 200
            assert res_dup.json()["reason"] == "bind_token_already_used"
            assert mock_send_dup.call_count == 1

        bind_token2 = create_max_notify_bind_token("test")
        payload_top_level_uid = {
            "update_type": "bot_started",
            "timestamp": 1795617002000,
            "user_id": 555444,
            "payload": f"/start {bind_token2}",
        }
        with patch("services.maxbot_service.send_max_notify_message") as mock_send_top:
            res_top = client.post("/api/maxbot/notify/webhook", json=payload_top_level_uid)
            assert res_top.status_code == 200
            assert res_top.json()["action"] == "bound_tenant"
            assert "555444" in store.get_setting("max_admin_chat_ids", "")
            assert mock_send_top.call_count == 1
    finally:
        store.set_setting("max_admin_chat_ids", prev_ids)
        store.set_setting("max_notify_used_bind_nonces", prev_nonces)
