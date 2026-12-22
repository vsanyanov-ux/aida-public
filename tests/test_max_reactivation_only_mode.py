# -*- coding: utf-8 -*-
"""
Тесты режима 'Только реактивация' (reactivation_only_mode) для личного MAX:
- Клиенты не из рассылки игнорируются во входящем вебхуке и не вызывают ИИ
- Ручные исходящие сообщения обычным клиентам не ставят сессию на паузу и не спамят в Секретарь
- Клиенты из рассылки реактивации (is_reactivation_target / last_campaign_send) обслуживаются штатно
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


def _make_store(reactivation_only: str = "1", session_state: dict | None = None):
    store = MagicMock()
    store.get_setting.side_effect = lambda key, default="": (
        reactivation_only if key == "reactivation_only_mode" else default
    )
    store.get_session_state.return_value = dict(session_state or {})
    store.get_session_messages.return_value = []
    return store


def test_is_reactivation_only_blocked_helper():
    from api.max_personal import _is_reactivation_only_blocked

    # Режим выключен -> никогда не блокируем
    store_off = _make_store("0")
    assert _is_reactivation_only_blocked(store_off, {}) is False

    # Режим включен, меток рассылки нет -> блокируем
    store_on = _make_store("1")
    assert _is_reactivation_only_blocked(store_on, {}) is True

    # Режим включен, есть одна из меток рассылки -> пропускаем
    assert _is_reactivation_only_blocked(store_on, {"is_reactivation_target": True}) is False
    assert _is_reactivation_only_blocked(store_on, {"last_campaign_send": 1700000000.0}) is False
    assert _is_reactivation_only_blocked(store_on, {"reactivation_message": "Привет!"}) is False


@pytest.mark.asyncio
async def test_webhook_ignores_non_reactivation_client_when_mode_enabled():
    from api.max_personal import max_personal_webhook_inner

    store = _make_store("1", session_state={})
    update = {
        "senderData": {
            "chatId": "148865608",
            "senderPhoneNumber": "79094265609",
            "senderName": "Оксана",
        },
        "messageData": {"textMessageData": {"textMessage": "Добрый день!"}},
    }

    with (
        patch("api.max_personal.get_store", return_value=store),
        patch("api.max_personal.resolve_real_phone", return_value="79094265609"),
        patch("api.max_personal.process_dialog_turn", new_callable=AsyncMock) as mock_dialog,
    ):
        res = await max_personal_webhook_inner(update, business_type="test")

    assert res == {"status": "ignored", "reason": "reactivation_only_mode"}
    mock_dialog.assert_not_awaited()
    store.save_session_state.assert_not_called()


@pytest.mark.asyncio
async def test_webhook_processes_reactivation_target_when_mode_enabled():
    from api.max_personal import max_personal_webhook_inner

    store = _make_store("1", session_state={"is_reactivation_target": True})
    update = {
        "senderData": {
            "chatId": "214268958",
            "senderPhoneNumber": "79886897809",
            "senderName": "Юлия",
        },
        "messageData": {"textMessageData": {"textMessage": "Да, хочу записаться"}},
    }

    dialog_reply = SimpleNamespace(
        status="ok",
        reply_text="Здравствуйте! С радостью подберём окошко.",
        ai_paused=False,
        handover_triggered=False,
    )

    with (
        patch("api.max_personal.get_store", return_value=store),
        patch("api.max_personal.resolve_real_phone", return_value="79886897809"),
        patch("api.max_personal.process_dialog_turn", new_callable=AsyncMock, return_value=dialog_reply) as mock_dialog,
        patch("api.max_personal.async_send_max_personal_message", new_callable=AsyncMock) as mock_send,
    ):
        res = await max_personal_webhook_inner(update, business_type="test")

    assert res == {"status": "ok"}
    mock_dialog.assert_awaited_once()
    mock_send.assert_awaited_once()


@pytest.mark.asyncio
async def test_outgoing_ignores_non_reactivation_client_without_secretary_spam():
    from api.max_personal import _process_max_outgoing

    store = _make_store("1", session_state={})
    update = {
        "senderData": {
            "chatId": "148865608",
            "senderPhoneNumber": "79094265609",
        },
        "messageData": {"textMessageData": {"textMessage": "Хорошо"}},
    }

    with (
        patch("api.max_personal.get_store", return_value=store),
        patch("api.max_personal.resolve_real_phone", return_value="79094265609"),
        patch("services.channel_pause_service.notify_pause_admin") as mock_notify,
    ):
        await _process_max_outgoing(update, business_type="test")

    store.save_session_state.assert_not_called()
    mock_notify.assert_not_called()


def test_new_tenant_defaults_to_reactivation_only_mode():
    import os
    import shutil
    from pathlib import Path
    from core.db.store import _STORES_CACHE, get_store
    from core.tenant import RUNTIME_TENANTS_PATH, invalidate_tenant_cache
    from scripts.create_tenant import provision_tenant

    project_root = Path(__file__).resolve().parent.parent
    slug = "new_reactivation_default_test"
    had_registry = RUNTIME_TENANTS_PATH.exists()
    prev_registry = RUNTIME_TENANTS_PATH.read_text(encoding="utf-8") if had_registry else None

    info = None
    try:
        info = provision_tenant(
            slug=slug,
            username="new_react_user",
            password="new_react_pass_2026",
            name="Тест Реактивация",
            subtitle="Косметология",
            channel="max_personal",
        )
        store = get_store(slug)
        assert store.get_setting("reactivation_only_mode", "0") == "1"

        # Повторный вызов provision_tenant не перезаписывает явно выключенный режим
        store.set_setting("reactivation_only_mode", "0")
        provision_tenant(
            slug=slug,
            username="new_react_user",
            password="new_react_pass_2026",
            name="Тест Реактивация",
            subtitle="Косметология",
            channel="max_personal",
        )
        assert store.get_setting("reactivation_only_mode", "1") == "0"
    finally:
        if had_registry and prev_registry is not None:
            RUNTIME_TENANTS_PATH.write_text(prev_registry, encoding="utf-8")
        elif RUNTIME_TENANTS_PATH.exists():
            RUNTIME_TENANTS_PATH.unlink()
        invalidate_tenant_cache()
        if info:
            db_rel = info["db_file"]
            _STORES_CACHE.pop(os.path.normpath(db_rel), None)
            for suffix in ("", "-wal", "-shm"):
                p = project_root / f"{db_rel}{suffix}"
                if p.exists():
                    try:
                        p.unlink()
                    except OSError:
                        pass
            prompt_file = Path(info["prompt_file"])
            if prompt_file.exists():
                prompt_file.unlink()
            kb_dir = Path(info["kb_dir"])
            if kb_dir.exists():
                shutil.rmtree(kb_dir, ignore_errors=True)
