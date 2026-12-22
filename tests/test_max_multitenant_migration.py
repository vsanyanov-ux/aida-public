# -*- coding: utf-8 -*-
"""
Регрессионные тесты готовности к одновременному запуску нескольких кабинетов на MAX Personal
(клиент №2 + перевод клиента №1 gladkaya с WhatsApp на MAX Personal).
"""

import asyncio
import os
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.db.store import _STORES_CACHE, get_store
from core.tenant import RUNTIME_TENANTS_PATH, get_tenant_ui_config, invalidate_tenant_cache
from llm import load_prompt_from_file
from scripts.create_tenant import provision_tenant


@pytest.fixture
def temp_max_tenant():
    slug = "clinic_two_max"
    had_registry = RUNTIME_TENANTS_PATH.exists()
    prev_registry = RUNTIME_TENANTS_PATH.read_text(encoding="utf-8") if had_registry else None

    info = provision_tenant(
        slug=slug,
        username="clinic_two_user",
        password="clinic_two_pass_2026",
        name="Клиника Марии",
        subtitle="Косметология & Уход",
        channel="max_personal",
        chat_id="777888999",
        profile="compact",
        specialist_name="Мария",
    )
    yield info

    if had_registry and prev_registry is not None:
        RUNTIME_TENANTS_PATH.write_text(prev_registry, encoding="utf-8")
    elif RUNTIME_TENANTS_PATH.exists():
        RUNTIME_TENANTS_PATH.unlink()

    invalidate_tenant_cache()
    db_rel = info["db_file"]
    _STORES_CACHE.pop(os.path.normpath(db_rel), None)
    for suffix in ("", "-wal", "-shm"):
        p = PROJECT_ROOT / f"{db_rel}{suffix}"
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


def test_max_personal_dedup_and_anti_echo_are_tenant_isolated(temp_max_tenant):
    """Одинаковые idMessage и текст у двух разных тенантов MAX Personal не должны подавлять друг друга."""
    from fastapi.testclient import TestClient
    from main import app
    from services.max_personal_service import is_recent_max_bot_message, register_recent_max_bot_message

    slug = temp_max_tenant["slug"]

    # 1. Anti-echo isolation
    register_recent_max_bot_message("123456", "Привет! Ждём вас завтра.", id_message="m-1", business_type="gladkaya")
    assert is_recent_max_bot_message("123456", "Привет! Ждём вас завтра.", id_message="m-1", business_type="gladkaya") is True
    assert is_recent_max_bot_message("123456", "Привет! Ждём вас завтра.", id_message="m-1", business_type=slug) is False

    # 2. Webhook dedup isolation across tenants
    client = TestClient(app)
    payload = {
        "typeWebhook": "incomingMessageReceived",
        "idMessage": "101",
        "senderData": {
            "chatId": "9001112233",
            "senderPhoneNumber": "79001112233",
            "senderName": "Ирина",
        },
        "messageData": {"textMessageData": {"textMessage": "Здравствуйте"}},
    }
    with patch("api.max_personal.max_personal_webhook_inner", new=AsyncMock(return_value={"status": "ok"})) as mock_inner:
        r1 = client.post("/api/max-personal/gladkaya/webhook", json=payload)
        assert r1.status_code == 200
        assert r1.json().get("reason") != "duplicate"

        r2 = client.post(f"/api/max-personal/{slug}/webhook", json=payload)
        assert r2.status_code == 200
        assert r2.json().get("reason") != "duplicate"

        # Повтор того же idMessage в том же тенанте должен считаться дубликатом
        r3 = client.post(f"/api/max-personal/{slug}/webhook", json=payload)
        assert r3.status_code == 200
        assert r3.json().get("reason") == "duplicate"
        assert mock_inner.call_count == 2


def test_reminders_route_to_max_personal_for_max_tenants(temp_max_tenant):
    """24h/2h напоминания и косметические напоминания должны идти в max_personal для MAX-тенанта."""
    from services import cosmetic_reminder_service, reminder_service

    slug = temp_max_tenant["slug"]
    t_store = get_store(slug)

    future_24h = datetime.now() + timedelta(hours=22)
    t_store.add_booking(
        client_name="Ольга",
        client_phone="79001234567",
        service_name="Уход за лицом",
        booking_date=future_24h.strftime("%Y-%m-%d"),
        booking_time=future_24h.strftime("%H:%M"),
        status="confirmed",
    )

    with patch("services.reminder_service.send_max_personal_message", return_value={"status": "ok"}) as mock_max_rem, \
         patch("services.reminder_service.send_whatsapp_message") as mock_wa_rem:
        sent = reminder_service.check_and_send_24h_reminders(business_type=slug)
        assert sent >= 1
        mock_max_rem.assert_called()
        mock_wa_rem.assert_not_called()

    # Проверка косметического напоминания и учёта паузы на max_personal_<phone>
    past_purchase_date = (datetime.now() - timedelta(days=50)).strftime("%Y-%m-%d")
    t_store.cosmetics.add_cosmetic_purchase(
        client_id=None,
        client_name="Анна",
        client_phone="79007654321",
        product_name="Крем с церамидами",
        product_type="cream",
        price=2500.0,
        purchase_date=past_purchase_date,
        lifecycle_days=45,
    )
    t_store.cosmetics.add_cosmetic_purchase(
        client_id=None,
        client_name="Вера",
        client_phone="79007654399",
        product_name="Крем с пептидами",
        product_type="cream",
        price=2800.0,
        purchase_date=past_purchase_date,
        lifecycle_days=45,
    )
    # Вера на паузе в max_personal
    t_store.save_session_state("max_personal_79007654399", {"ai_paused": True})

    with patch("services.cosmetic_reminder_service.send_max_personal_message", return_value={"status": "ok"}) as mock_max_cosm, \
         patch("services.cosmetic_reminder_service.send_whatsapp_message") as mock_wa_cosm:
        sent_cosm = cosmetic_reminder_service.check_and_send_cosmetic_reminders(force_send=True, business_type=slug)
        assert sent_cosm == 1
        assert mock_max_cosm.call_count == 1
        assert mock_max_cosm.call_args.kwargs.get("phone") == "79007654321"
        mock_wa_cosm.assert_not_called()


def test_call_bridge_dispatches_via_max_personal_without_gladkaya_leak(temp_max_tenant):
    """Мост звонков для MAX-тенанта шлёт в max_personal и не подставляет ботов/телефоны Гладкой."""
    from services.call_bridge_service import handle_incoming_call

    slug = temp_max_tenant["slug"]
    with patch("services.call_bridge_service.send_max_personal_message", return_value={"status": "ok"}) as mock_max_cb, \
         patch("services.call_bridge_service.send_whatsapp_message") as mock_wa_cb:
        res = handle_incoming_call(
            raw_phone="+79003334455",
            provider="test_tel",
            call_type="missed",
            business_type=slug,
            force=True,
        )
        assert res["success"] is True
        assert "max_personal" in res["channels"]
        mock_max_cb.assert_called_once()
        mock_wa_cb.assert_not_called()
        assert "GladkayaBeautyBot" not in res["message"]
        assert "79001312982" not in res["message"]


def test_dynamic_specialist_handover_and_isolated_prompt_fallback(temp_max_tenant):
    """Словесный хэндовер работает по specialist_name тенанта, а отсутствующий промпт не откатывается на gladkaya.md."""
    from services.dialog_engine import process_dialog_turn

    slug = temp_max_tenant["slug"]

    # 1. Изолированный промпт без файла не должен возвращать текст gladkaya.md
    prompt_path = Path(temp_max_tenant["prompt_file"])
    if prompt_path.exists():
        prompt_path.unlink()
    loaded = load_prompt_from_file(slug)
    assert "Строителей, 8" not in loaded
    assert "Гладкая" not in loaded

    # 2. Динамический хэндовер на специалиста "Мария"
    session_id = f"max_personal_79005556677_{slug}"
    with patch("services.dialog_engine.call_yandex_gpt", return_value="Уточню этот нюанс у Марии, она свяжется с вами в ближайшее время!"), \
         patch("services.dialog_engine.notify_admins_telegram", return_value=[777888999]) as mock_tg:
        res = asyncio.run(
            process_dialog_turn(
                session_id=session_id,
                user_message="У меня сложная реакция, подскажите по препарату",
                business_type=slug,
                channel="max_personal",
                chat_id="777111",
                sender_phone="79005556677",
                client_name="Светлана",
            )
        )
        assert res.is_handover is True
        assert res.is_paused is True
        assert res.status == "handover"
        mock_tg.assert_called()


def test_gladkaya_ui_config_enables_max_personal_side_by_side():
    """У gladkaya при primary_channel=whatsapp должна быть доступна кнопка привязки MAX Personal для плавного переезда."""
    ui_cfg = get_tenant_ui_config("gladkaya")
    assert ui_cfg["primary_channel"] == "whatsapp"
    assert ui_cfg["show_max_personal_settings"] is True
    assert ui_cfg["specialist_name"] == "Татьяна"
