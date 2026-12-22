# -*- coding: utf-8 -*-
"""
Тесты пунктов 1 и 2 Фазы 2:
1. Удаление мёртвого кода (core/llm/router.py, write_*.py), усиление .dockerignore и non-root в Dockerfile.
2. Единый сервис паузы/снятия паузы/уведомлений (services/channel_pause_service.py) для 4 каналов.
"""

from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from core.db.store import get_store
from services.channel_pause_service import (
    dispatch_channel_unpause,
    parse_unpause_callback,
    pause_session_and_notify,
    unpause_session_and_notify,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_dead_code_removed_and_docker_hardened():
    assert not (PROJECT_ROOT / "core" / "llm" / "router.py").exists()
    assert not (PROJECT_ROOT / "write_router.py").exists()
    assert not (PROJECT_ROOT / "write_parsing.py").exists()

    dockerfile = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "USER appuser" in dockerfile
    assert "useradd -u 1000" in dockerfile

    dockerignore = (PROJECT_ROOT / ".dockerignore").read_text(encoding="utf-8")
    for entry in ("*.db", "backups/", ".wwebjs_auth/", "Tatyana/"):
        assert entry in dockerignore


def test_pause_and_unpause_session_with_cooldown(monkeypatch):
    s = get_store("test")
    sid = "whatsapp_79995554433@c.us"
    s.save_session_state(sid, {"ai_paused": False, "last_paused_notify_time": 0.0})

    sent_calls = []

    def fake_notify(**kwargs):
        sent_calls.append(kwargs)
        return True

    monkeypatch.setattr("services.channel_pause_service.notify_admins_telegram", fake_notify)

    # Первый вызов отправляет уведомление
    state1, notified1 = pause_session_and_notify(
        business_type="test",
        session_id=sid,
        notify_text="pause test",
        callback_data="unpause_wa_79995554433@c.us",
        cooldown_seconds=60.0,
    )
    assert state1["ai_paused"] is True
    assert notified1 is True
    assert len(sent_calls) == 1

    # Повторный вызов в пределах 60 сек не спамит в Telegram
    state2, notified2 = pause_session_and_notify(
        business_type="test",
        session_id=sid,
        notify_text="pause test",
        callback_data="unpause_wa_79995554433@c.us",
        cooldown_seconds=60.0,
    )
    assert state2["ai_paused"] is True
    assert notified2 is False
    assert len(sent_calls) == 1

    # Снятие паузы сбрасывает ai_paused и last_paused_notify_time
    state3 = unpause_session_and_notify(
        business_type="test",
        session_id=sid,
        notify_text="unpause test",
    )
    assert state3["ai_paused"] is False
    assert state3["last_paused_notify_time"] == 0.0
    assert len(sent_calls) == 2


@pytest.mark.asyncio
async def test_dispatch_channel_unpause_routes_all_four_channels():
    assert parse_unpause_callback("unpause_wa_7900@c.us", "gladkaya")[0] == "whatsapp"
    assert parse_unpause_callback("unpause_maxp_12345", "test")[0] == "max_personal"
    assert parse_unpause_callback("unpause_max_555", "gladkaya")[0] == "maxbot"
    assert parse_unpause_callback("unpause_tg_777", "test")[0] == "telegram"
    assert parse_unpause_callback("unknown_cb", "test") is None

    with patch("api.whatsapp.trigger_whatsapp_reply", new_callable=AsyncMock) as m_wa:
        ok, label = await dispatch_channel_unpause("unpause_wa_79001112233@c.us", business_type="test")
        assert ok is True and label == "WhatsApp"
        m_wa.assert_awaited_once()

    with patch("api.max_personal.trigger_max_personal_reply", new_callable=AsyncMock) as m_mp:
        ok, label = await dispatch_channel_unpause("unpause_maxp_998877", business_type="test")
        assert ok is True and label == "MAX (личный)"
        m_mp.assert_awaited_once()

    with patch("api.maxbot.trigger_maxbot_reply", new_callable=AsyncMock) as m_mb:
        ok, label = await dispatch_channel_unpause("unpause_max_4455", business_type="test")
        assert ok is True and label == "MAX Bot"
        m_mb.assert_awaited_once()

    with patch("api.telegram.trigger_telegram_reply", new_callable=AsyncMock) as m_tg:
        ok, label = await dispatch_channel_unpause("unpause_tg_1122", business_type="test")
        assert ok is True and label == "Telegram"
        m_tg.assert_awaited_once()
