# -*- coding: utf-8 -*-
"""
Регрессионные тесты изоляции личных диалогов MAX Personal:
- Игнорирование групповых чатов, каналов, комментариев к постам и «Избранного»
  в max_bridge/server.py и api/max_personal.py
- Полный сброс профиля (name/phone/user_id) при wipe_session=True в TenantMaxSession
"""

import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_max_bridge_module():
    bridge_path = PROJECT_ROOT / "max_bridge" / "server.py"
    spec = importlib.util.spec_from_file_location("max_bridge_filter_testmod", str(bridge_path))
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.asyncio
async def test_max_bridge_ignores_group_channel_and_saved_messages(tmp_path):
    bridge_mod = _load_max_bridge_module()
    sess = bridge_mod.TenantMaxSession("test", tmp_path)

    group_chat = SimpleNamespace(id=-68149632966714, type="CHAT", is_group=True, is_channel=False, is_dialog=False)
    channel_chat = SimpleNamespace(id=-79008694098092, type="CHANNEL", is_group=False, is_channel=True, is_dialog=False)
    dialog_chat = SimpleNamespace(id=201995213, type="DIALOG", is_group=False, is_channel=False, is_dialog=True)
    client = SimpleNamespace(chats=[group_chat, channel_chat, dialog_chat])

    # Групповой чат (отрицательный id и is_group=True)
    assert await sess.is_personal_dialog_message(client, SimpleNamespace(post_id=None), -68149632966714) is False
    # Канал
    assert await sess.is_personal_dialog_message(client, SimpleNamespace(post_id=None), -79008694098092) is False
    # Комментарий к посту канала
    assert await sess.is_personal_dialog_message(client, SimpleNamespace(post_id=555), 201995213) is False
    # Избранное / self-chat (id <= 0)
    assert await sess.is_personal_dialog_message(client, SimpleNamespace(post_id=None), 0) is False
    # Неизвестный отрицательный chat_id (отсутствующий в кэше chats)
    assert await sess.is_personal_dialog_message(client, SimpleNamespace(post_id=None), -73183463094372) is False
    # Валидный личный диалог 1-на-1
    assert await sess.is_personal_dialog_message(client, SimpleNamespace(post_id=None), 201995213) is True


@pytest.mark.asyncio
async def test_max_bridge_wipe_session_clears_previous_owner_profile(tmp_path):
    bridge_mod = _load_max_bridge_module()
    sess = bridge_mod.TenantMaxSession("test", tmp_path)
    (sess.session_dir / "session.db").write_text("dummy", encoding="utf-8")
    sess.save_auth_meta("qr", "79281518795")
    sess.phone = "79281518795"
    sess.user_id = 609422624
    sess.name = "Vladimir"
    sess.auth_mode = "qr"
    sess.authenticated = True

    await sess.shutdown_client(wipe_session=True)

    assert sess.authenticated is False
    assert sess.phone is None
    assert sess.user_id is None
    assert sess.name is None
    assert sess.auth_mode is None
    assert not (sess.session_dir / "session.db").exists()
    assert not sess.auth_meta_file.exists()


@pytest.mark.asyncio
async def test_api_max_personal_ignores_group_chat_webhooks():
    from api.max_personal import is_max_group_or_channel_chat, max_personal_webhook_inner

    assert is_max_group_or_channel_chat("-68149632966714") is True
    assert is_max_group_or_channel_chat("0") is True
    assert is_max_group_or_channel_chat("201995213", {"chatType": "chat"}) is True
    assert is_max_group_or_channel_chat("201995213", {"senderData": {"isGroup": True}}) is True
    assert is_max_group_or_channel_chat("201995213", {"chatType": "dialog"}) is False

    update = {
        "typeWebhook": "incomingMessageReceived",
        "chatId": "-68149632966714",
        "senderData": {
            "chatId": "-68149632966714",
            "senderPhoneNumber": "79198976121",
            "senderName": "Участник группы",
        },
        "messageData": {
            "typeMessage": "textMessage",
            "textMessageData": {"textMessage": "Добрый день, а будет запись?"},
        },
    }
    with (
        patch("api.max_personal.process_dialog_turn", new=AsyncMock()) as mock_turn,
        patch("api.max_personal.async_send_max_personal_message", new=AsyncMock()) as mock_send,
    ):
        res = await max_personal_webhook_inner(update, business_type="test")
        assert res["status"] == "ignored"
        assert res["reason"] == "group_or_channel_chat"
        mock_turn.assert_not_called()
        mock_send.assert_not_called()
