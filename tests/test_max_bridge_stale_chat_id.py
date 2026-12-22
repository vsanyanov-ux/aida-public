# -*- coding: utf-8 -*-
"""
tests/test_max_bridge_stale_chat_id.py — Регрессионные тесты пере-резолва устаревшего chat_id
в max_bridge при смене аккаунта MAX (ошибка not.found / common.finder).
"""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from max_bridge.server import SendMessageBody, TenantMaxSession, _handle_send_message


def _make_fake_client(
    my_id: int = 164738467,
    stale_chat_id: int = 612583943,
    fresh_user_id: int = 555000111,
    fresh_chat_id: int = 719738580,
    find_user: bool = True,
    send_error: str | None = None,
):
    client = SimpleNamespace()
    client.is_connected = True
    client.chats = []
    client.me = SimpleNamespace(contact=SimpleNamespace(id=my_id))
    client.get_chat_id = lambda uid, mid: fresh_chat_id if uid == fresh_user_id else (uid ^ mid)

    async def _search_by_phone(phone_str: str):
        if find_user and "79001312982" in phone_str:
            return SimpleNamespace(id=fresh_user_id)
        return None

    async def _import_contacts(_contacts):
        return []

    sent_calls = []

    async def _send_message(chat_id: int, text: str):
        sent_calls.append((chat_id, text))
        if send_error:
            raise RuntimeError(send_error)
        if chat_id == stale_chat_id:
            raise RuntimeError(
                "Не найдено Key: common.finder, args: [User,760414116,]. (Не найдено) [not.found]"
            )
        return SimpleNamespace(id=99887766)

    client.search_by_phone = AsyncMock(side_effect=_search_by_phone)
    client.import_contacts = AsyncMock(side_effect=_import_contacts)
    client.send_message = AsyncMock(side_effect=_send_message)
    client._sent_calls = sent_calls
    return client


def test_stale_chat_id_falls_back_to_phone_lookup_on_not_found(tmp_path):
    """Реальный кейс: в БД/кэше остался старый chat_id от прошлого аккаунта, но передан phone."""
    sess = TenantMaxSession("test", tmp_path)
    sess.user_id = 164738467
    sess.save_mapping("79001312982", 612583943, target_user_id=760414116)

    fake_client = _make_fake_client(
        my_id=164738467,
        stale_chat_id=612583943,
        fresh_user_id=555000111,
        fresh_chat_id=719738580,
    )
    sess.client = fake_client

    body = SendMessageBody(
        chatId="612583943",
        phone="79001312982",
        message="Тестовая рассылка",
    )
    res = asyncio.run(_handle_send_message(sess, body))

    assert res["status"] == "ok"
    assert res["chatId"] == "719738580"
    assert res["phone"] == "79001312982"
    assert fake_client._sent_calls == [
        (612583943, "Тестовая рассылка"),
        (719738580, "Тестовая рассылка"),
    ]
    assert sess.phone_to_chat["79001312982"] == 719738580
    assert "612583943" not in sess.chat_to_phone
    assert sess.chat_to_phone["719738580"] == "79001312982"


def test_stale_chat_id_without_phone_in_body_uses_cached_chat_to_phone(tmp_path):
    """Граничный случай: body.phone пустой, но телефон есть в chat_to_phone кэше до инвалидации."""
    sess = TenantMaxSession("test", tmp_path)
    sess.user_id = 164738467
    sess.save_mapping("79001312982", 612583943, target_user_id=760414116)

    fake_client = _make_fake_client()
    sess.client = fake_client

    body = SendMessageBody(chatId="612583943", phone="", message="Привет")
    res = asyncio.run(_handle_send_message(sess, body))

    assert res["status"] == "ok"
    assert res["chatId"] == "719738580"
    assert res["phone"] == "79001312982"


def test_non_not_found_error_does_not_retry_and_raises_502(tmp_path):
    """Негативный кейс: ошибка блокировки/сети не должна маскироваться или вызывать лишний поиск."""
    sess = TenantMaxSession("test", tmp_path)
    sess.user_id = 164738467
    fake_client = _make_fake_client(send_error="User is restricted [error.user.blocked.send]")
    sess.client = fake_client

    body = SendMessageBody(chatId="612583943", phone="79001312982", message="Привет")
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(_handle_send_message(sess, body))

    assert exc_info.value.status_code == 502
    assert fake_client.search_by_phone.await_count == 0


def test_stale_chat_id_when_user_not_found_by_phone_raises_404(tmp_path):
    """Негативный кейс: если старый chat_id не найден и по телефону пользователь не найден — 404."""
    sess = TenantMaxSession("test", tmp_path)
    sess.user_id = 164738467
    fake_client = _make_fake_client(find_user=False)
    sess.client = fake_client

    body = SendMessageBody(chatId="612583943", phone="79001312982", message="Привет")
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(_handle_send_message(sess, body))

    assert exc_info.value.status_code == 404


def test_wipe_session_clears_phone_chat_map(tmp_path):
    """Граничный случай: при сбросе сессии (смена аккаунта) карта phone_chat_map.json очищается."""
    sess = TenantMaxSession("test", tmp_path)
    sess.save_mapping("79001312982", 612583943, target_user_id=760414116)
    assert sess.phone_chat_map_file.exists()

    asyncio.run(sess.shutdown_client(wipe_session=True))

    assert sess.phone_to_chat == {}
    assert sess.chat_to_phone == {}
    assert not sess.phone_chat_map_file.exists()
