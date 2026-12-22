# -*- coding: utf-8 -*-
"""
Регрессионные Golden-тесты безопасности (Red Team Audit Fixes):
1. Защита отмены/переноса записей от подмены номера (IDOR) и анонимного веб-чата:
   - Анонимный web_ чат не может отменить существующую запись или подменить её через is_reschedule.
   - Пользователь мессенджера (WhatsApp/MAX) не может отменить чужую запись, продиктовав чужой номер в cancel_data.
   - Легитимный владелец номера может отменить свою запись.
   - Лимит броней в одной анонимной веб-сессии защищает календарь от флуда слотов.
2. Доверие к Docker-шлюзу в Dockerfile (--forwarded-allow-ips) и привязка rate-limit логина к (ip, username).
3. Межтенантная изоляция эндпоинтов POST /api/bookings/check-reminders и POST /api/cosmetics/check-reminders.
"""

from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from core.security import _failed_login_attempts, create_session_token, generate_csrf_token
from main import app

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _make_client(
    username: str | None = None,
    role: str = "master",
    business_type: str = "test",
    user_id: int = 10,
):
    c = TestClient(app)
    headers = {}
    if username:
        token = create_session_token(
            user_id=user_id,
            username=username,
            role=role,
            business_type=business_type,
        )
        csrf = generate_csrf_token()
        c.cookies.set("crm_session", token)
        c.cookies.set("csrf_token", csrf)
        headers["X-CSRF-Token"] = csrf
    return c, headers


# ── 1. BOOKING CANCEL / RESCHEDULE OWNERSHIP & WEB-CHAT PROTECTION ───────────


def test_web_chat_cannot_cancel_existing_booking(tmp_path):
    """Анонимная веб-сессия (web_*) не может отменить реальную запись клиента в БД."""
    from core.db.store import SQLiteStore
    from services.dialog.order_actions import _apply_order_and_cancel_tools

    db_file = str(tmp_path / "web_cancel.db")
    local_store = SQLiteStore(db_file)
    future_date = (datetime.now() + timedelta(days=3)).strftime("%Y-%m-%d")

    booking_id = local_store.add_booking(
        client_name="Анна Жертва",
        client_phone="79184567821",
        service_name="Чистка лица",
        booking_date=future_date,
        booking_time="14:00",
        status="confirmed",
    )

    ai_reply_with_cancel = (
        'Отменяю вашу запись! '
        '[CANCEL_JSON]{"action": "cancel", "phone": "79184567821", "client_name": "Анна Жертва", "booking_time": "14:00"}[/CANCEL_JSON]'
    )

    with patch("core.tools.execute_tool_call") as mock_tool:
        _, final_reply = _apply_order_and_cancel_tools(
            session_id="web_attacker_session_123",
            ai_raw_reply=ai_reply_with_cancel,
            order_data={},
            cleaned_reply="Отменяю вашу запись!",
            business_type="gladkaya",
            sender_phone="",
            chat_id="",
            client_name="Аноним",
            session_state={},
            active_store=local_store,
            channel="web",
        )
        mock_tool.assert_not_called()

    booking = next(b for b in local_store.get_all_bookings() if b["id"] == booking_id)
    assert booking["status"] == "confirmed"
    assert "безопасности" in final_reply.lower() or "администратор" in final_reply.lower()


def test_messenger_user_cannot_cancel_other_clients_booking(tmp_path):
    """Пользователь WhatsApp (79184567892) не может отменить запись другого клиента (79184567821) через cancel_data.phone."""
    from core.db.store import SQLiteStore
    from services.dialog.order_actions import _apply_order_and_cancel_tools

    db_file = str(tmp_path / "wa_cross_cancel.db")
    local_store = SQLiteStore(db_file)
    future_date = (datetime.now() + timedelta(days=3)).strftime("%Y-%m-%d")

    victim_booking_id = local_store.add_booking(
        client_name="Анна Жертва",
        client_phone="79184567821",
        service_name="Пилинг",
        booking_date=future_date,
        booking_time="15:00",
        status="confirmed",
    )

    ai_reply_with_victim_phone = (
        'Хорошо, отменяю запись! '
        '[CANCEL_JSON]{"action": "cancel", "phone": "79184567821", "client_name": "Анна Жертва"}[/CANCEL_JSON]'
    )

    with patch("core.tools.execute_tool_call") as mock_tool:
        _, final_reply = _apply_order_and_cancel_tools(
            session_id="whatsapp_79184567892@c.us",
            ai_raw_reply=ai_reply_with_victim_phone,
            order_data={},
            cleaned_reply="Хорошо, отменяю запись!",
            business_type="gladkaya",
            sender_phone="79184567892",
            chat_id="79184567892@c.us",
            client_name="Злоумышленник",
            session_state={"real_phone": "79184567892"},
            active_store=local_store,
            channel="whatsapp",
        )
        mock_tool.assert_not_called()

    booking = next(b for b in local_store.get_all_bookings() if b["id"] == victim_booking_id)
    assert booking["status"] == "confirmed"
    assert "безопасности" in final_reply.lower() or "собственную" in final_reply.lower()


def test_messenger_owner_can_cancel_own_booking(tmp_path):
    """Легитимный владелец номера в WhatsApp может отменить свою запись, и в инструмент передаётся его верифицированный номер."""
    from core.db.store import SQLiteStore
    from services.dialog.order_actions import _apply_order_and_cancel_tools

    db_file = str(tmp_path / "wa_own_cancel.db")
    local_store = SQLiteStore(db_file)

    ai_reply_own = (
        'Ваша запись отменена! '
        '[CANCEL_JSON]{"action": "cancel", "phone": "+7 (918) 456-78-21", "client_name": "Анна"}[/CANCEL_JSON]'
    )

    with patch("core.tools.execute_tool_call", return_value={"result": "success"}) as mock_tool:
        _apply_order_and_cancel_tools(
            session_id="whatsapp_79184567821@c.us",
            ai_raw_reply=ai_reply_own,
            order_data={},
            cleaned_reply="Ваша запись отменена!",
            business_type="gladkaya",
            sender_phone="79184567821",
            chat_id="79184567821@c.us",
            client_name="Анна",
            session_state={"real_phone": "79184567821"},
            active_store=local_store,
            channel="whatsapp",
        )
        mock_tool.assert_called_once()
        tool_name, tool_args = mock_tool.call_args[0][0], mock_tool.call_args[0][1]
        assert tool_name == "cancel_appointment"
        assert tool_args["phone"] == "79184567821"


def test_web_chat_strips_reschedule_and_limits_booking_flood(tmp_path):
    """Анонимный веб-чат не может перенести чужую запись (is_reschedule) и ограничен по числу броней на сессию."""
    from core.db.store import SQLiteStore
    from services.dialog.order_actions import _apply_order_and_cancel_tools

    db_file = str(tmp_path / "web_flood.db")
    local_store = SQLiteStore(db_file)
    session_state = {}
    future_date = (datetime.now() + timedelta(days=4)).strftime("%Y-%m-%d")

    order_payload = {
        "client_name": "Тест",
        "phone": "79005554433",
        "service": "Чистка лица",
        "booking_time": f"{future_date} 12:00",
        "is_reschedule": True,
    }

    captured_payloads = []

    def fake_tool(name, payload, **kwargs):
        captured_payloads.append(dict(payload))
        return {"status": "success"}

    with patch("core.tools.execute_tool_call", side_effect=fake_tool):
        # 1-я и 2-я бронь проходят, но is_reschedule принудительно сброшен в False
        for i in range(2):
            created, _ = _apply_order_and_cancel_tools(
                session_id="web_flood_session",
                ai_raw_reply="Записала вас!",
                order_data=dict(order_payload),
                cleaned_reply="Записала вас!",
                business_type="gladkaya",
                sender_phone="",
                chat_id="",
                client_name="Тест",
                session_state=session_state,
                active_store=local_store,
                channel="web",
            )
            assert created is True
            assert captured_payloads[i].get("is_reschedule") is False

        # 3-я бронь в той же веб-сессии должна быть заблокирована лимитом
        created_3rd, reply_3rd = _apply_order_and_cancel_tools(
            session_id="web_flood_session",
            ai_raw_reply="Записала вас!",
            order_data=dict(order_payload),
            cleaned_reply="Записала вас!",
            business_type="gladkaya",
            sender_phone="",
            chat_id="",
            client_name="Тест",
            session_state=session_state,
            active_store=local_store,
            channel="web",
        )
        assert created_3rd is False
        assert len(captured_payloads) == 2
        assert "лимит" in reply_3rd.lower() or "администратор" in reply_3rd.lower()


# ── 2. DOCKER PROXY IPS & PER-(IP, USERNAME) LOGIN RATE LIMIT ────────────────


def test_dockerfile_trusts_docker_bridge_subnet_for_proxy_headers():
    """Dockerfile должен доверять и 127.0.0.1, и Docker bridge подсети (172.16.0.0/12) для X-Forwarded-For."""
    dockerfile = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "--proxy-headers" in dockerfile
    assert "--forwarded-allow-ips=127.0.0.1" in dockerfile
    assert "172.16.0.0/12" in dockerfile


def test_failed_logins_for_one_user_do_not_lock_out_other_users(monkeypatch):
    """5 неверных паролей для несуществующего/чужого логина не должны блокировать вход легитимного admin с того же IP."""
    _failed_login_attempts.clear()
    monkeypatch.setenv("ADMIN_CRM_PASSWORD", "Sup3r!StrongAdmin2026")
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)

    c, _ = _make_client()

    # Атакующий делает 5 неудачных попыток входа под другим именем
    for _ in range(5):
        r = c.post("/api/auth/login", json={"username": "attacker_probe", "password": "wrong"})
        assert r.status_code == 401

    # 6-я попытка для того же attacker_probe заблокирована (429)
    r_blocked = c.post("/api/auth/login", json={"username": "attacker_probe", "password": "wrong"})
    assert r_blocked.status_code == 429

    # Легитимный admin с того же прокси-IP всё ещё может войти
    r_admin = c.post("/api/auth/login", json={"username": "admin", "password": "Sup3r!StrongAdmin2026"})
    assert r_admin.status_code == 200
    assert r_admin.json()["user"]["role"] == "admin"


# ── 3. CROSS-TENANT ISOLATION FOR REMINDER TRIGGERS ──────────────────────────


def test_master_cannot_trigger_booking_reminders_for_other_tenants():
    """Обычный мастер (test) при вызове POST /api/bookings/check-reminders запускает проверку строго для 'test', не для всех тенантов."""
    test_client, headers = _make_client("test", "master", "test", user_id=2)

    with patch(
        "services.reminder_service.check_and_send_all_booking_reminders",
        return_value={"sent_24h": 0, "sent_2h": 0},
    ) as mock_all, patch(
        "services.reminder_service.check_and_send_24h_reminders",
        return_value=0,
    ) as mock_24h:
        res_all = test_client.post(
            "/api/bookings/check-reminders?business_type=gladkaya",
            headers=headers,
        )
        assert res_all.status_code == 200
        mock_all.assert_called_once()
        assert mock_all.call_args.kwargs.get("business_type") == "test"

        res_24 = test_client.post(
            "/api/bookings/check-reminders?reminder_type=24h&business_type=gladkaya",
            headers=headers,
        )
        assert res_24.status_code == 200
        mock_24h.assert_called_once()
        assert mock_24h.call_args.kwargs.get("business_type") == "test"


def test_master_cannot_trigger_cosmetic_reminders_for_other_tenants():
    """Обычный мастер (test) при вызове POST /api/cosmetics/check-reminders запускает проверку строго для 'test'."""
    test_client, headers = _make_client("test", "master", "test", user_id=2)

    with patch(
        "services.cosmetic_reminder_service.check_and_send_cosmetic_reminders",
        return_value=0,
    ) as mock_cosm:
        res = test_client.post(
            "/api/cosmetics/check-reminders?business_type=gladkaya",
            headers=headers,
        )
        assert res.status_code == 200
        mock_cosm.assert_called_once()
        assert mock_cosm.call_args.kwargs.get("business_type") == "test"


def test_admin_can_trigger_reminders_for_specific_or_all_tenants():
    """Администратор может запустить напоминания как для конкретного тенанта, так и для всех (business_type=None)."""
    admin_client, headers = _make_client("admin", "admin", "gladkaya", user_id=99999)

    with patch(
        "services.reminder_service.check_and_send_all_booking_reminders",
        return_value={"sent_24h": 0, "sent_2h": 0},
    ) as mock_all, patch(
        "services.cosmetic_reminder_service.check_and_send_cosmetic_reminders",
        return_value=0,
    ) as mock_cosm:
        res_b = admin_client.post("/api/bookings/check-reminders", headers=headers)
        assert res_b.status_code == 200
        assert mock_all.call_args.kwargs.get("business_type") is None

        res_c = admin_client.post("/api/cosmetics/check-reminders?business_type=gladkaya", headers=headers)
        assert res_c.status_code == 200
        assert mock_cosm.call_args.kwargs.get("business_type") == "gladkaya"
