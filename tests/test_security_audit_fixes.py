# -*- coding: utf-8 -*-
"""
Регрессионные security-тесты для 3 уязвимостей из аудита:
1. Token confusion: web_chat / max_qr токены не должны приниматься как crm_session.
2. Закрытие публичной раздачи /media_29036565 (авторизация, изоляция тенанта, фильтр расширений).
3. MaxBot /notify/webhook: одноразовый подписанный bind-токен, запрет подделки админ-действий
   (включая ловушку подстроки user_id) и fail-closed для verify_maxbot_webhook в production.
"""

import base64
import hashlib
import hmac
import json
import os
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

import main
from core.db.store import get_store
from core.security import (
    SESSION_SECRET_KEY,
    create_max_qr_token,
    create_session_token,
    create_web_chat_token,
    verify_max_qr_token,
    verify_session_token,
    verify_web_chat_token,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def anon_client():
    return TestClient(main.app)


def test_web_chat_and_max_qr_tokens_cannot_access_crm(anon_client):
    web_token = create_web_chat_token("web_attacker", "gladkaya")
    qr_token = create_max_qr_token("test", ttl_seconds=3600)

    # Положительная проверка: токены валидны строго в своём домене
    assert verify_web_chat_token(web_token) is not None
    assert verify_max_qr_token(qr_token) is not None

    # Негативная проверка: чужие токены не проходят verify_session_token
    assert verify_session_token(web_token) is None
    assert verify_session_token(qr_token) is None

    # Вручную подписанный legacy/чужой payload без purpose="crm_session" или user_id/username
    for bad_payload in (
        {"user_id": 1, "username": "gladkaya", "role": "admin", "exp": int(time.time()) + 3600},
        {"purpose": "crm_session", "role": "admin", "exp": int(time.time()) + 3600},
        {"purpose": "crm_session", "user_id": 1, "username": "", "exp": int(time.time()) + 3600},
    ):
        raw_b64 = base64.urlsafe_b64encode(json.dumps(bad_payload).encode()).decode()
        raw_sig = hmac.new(
            SESSION_SECRET_KEY.encode(),
            raw_b64.encode(),
            hashlib.sha256,
        ).hexdigest()
        assert verify_session_token(f"{raw_b64}.{raw_sig}") is None

    # Атака через Authorization: Bearer <web_token> и Cookie: crm_session=<web_token>
    for path in ("/api/clients", "/api/orders", "/api/kb/files"):
        res_bearer = anon_client.get(path, headers={"Authorization": f"Bearer {web_token}"})
        assert res_bearer.status_code == 401, f"{path} accepted web_token via Bearer"

        res_cookie = anon_client.get(path, cookies={"crm_session": web_token})
        assert res_cookie.status_code == 401, f"{path} accepted web_token via Cookie"

    res_check = anon_client.get("/api/auth/check", headers={"Authorization": f"Bearer {web_token}"})
    assert res_check.status_code == 200
    assert res_check.json() == {"authenticated": False}

    # Попытка обойти CSRF + авторизацию через Bearer <web_token> на мутирующем POST
    res_post = anon_client.post(
        "/api/clients",
        headers={"Authorization": f"Bearer {web_token}"},
        json={"name": "Attacker", "phone": "79001112233"},
    )
    assert res_post.status_code == 401

    # Положительная проверка: легитимная CRM-сессия продолжает работать
    crm_token = create_session_token(
        user_id=1,
        username="gladkaya",
        role="admin",
        business_type="gladkaya",
    )
    assert verify_session_token(crm_token) is not None
    res_ok = anon_client.get("/api/orders", cookies={"crm_session": crm_token})
    assert res_ok.status_code == 200


def test_media_29036565_requires_auth_tenant_and_image_extension(anon_client):
    # 1. Анонимный доступ полностью закрыт
    for path in (
        "/media_29036565/clients_catalog.json",
        "/media_29036565/clients_media_index.json",
        "/media_29036565/CLIENT_CARDS_CATALOG.md",
        "/media_29036565/2026-09-07/photo_01.webp",
    ):
        res = anon_client.get(path)
        assert res.status_code == 401, f"Expected 401 for anonymous {path}, got {res.status_code}"

    # 2. Не-админ чужого тенанта (test) не имеет доступа к медиа gladkaya
    test_token = create_session_token(
        user_id=77,
        username="test",
        role="master",
        business_type="test",
    )
    res_cross = anon_client.get(
        "/media_29036565/2026-09-07/photo_01.webp",
        cookies={"crm_session": test_token},
    )
    assert res_cross.status_code == 403

    # 3. Авторизованный пользователь gladkaya/admin не может скачивать JSON/MD индексы
    admin_token = create_session_token(
        user_id=1,
        username="gladkaya",
        role="admin",
        business_type="gladkaya",
    )
    for forbidden_file in (
        "/media_29036565/clients_catalog.json",
        "/media_29036565/clients_media_index.json",
        "/media_29036565/CLIENT_CARDS_CATALOG.md",
        "/media_29036565/2026-08-25/messages_dump.json",
    ):
        res_non_img = anon_client.get(forbidden_file, cookies={"crm_session": admin_token})
        assert res_non_img.status_code == 403, f"Expected 403 for {forbidden_file}, got {res_non_img.status_code}"

    # 4. Path traversal заблокирован
    for traversal in ("/media_29036565/../.env", "/media_29036565/..%2Fmain.py"):
        res_trav = anon_client.get(traversal, cookies={"crm_session": admin_token})
        assert res_trav.status_code in (400, 403, 404)
        assert res_trav.status_code != 200

    # 5. Легитимное изображение доступно для gladkaya с private Cache-Control и nosniff
    target_photo = PROJECT_ROOT / "media_29036565" / "2026-09-07" / "photo_01.webp"
    created_temp = False
    if not target_photo.exists():
        target_photo.parent.mkdir(parents=True, exist_ok=True)
        target_photo.write_bytes(b"RIFF\x00\x00\x00\x00WEBP")
        created_temp = True
    try:
        res_ok = anon_client.get(
            "/media_29036565/2026-09-07/photo_01.webp",
            cookies={"crm_session": admin_token},
        )
        assert res_ok.status_code == 200
        assert "private" in res_ok.headers.get("cache-control", "").lower()
        assert res_ok.headers.get("x-content-type-options", "").lower() == "nosniff"
    finally:
        if created_temp and target_photo.exists():
            target_photo.unlink()

    # 6. Публичный HTML /crm не содержит внутренний путь /media_29036565/
    res_crm = anon_client.get("/crm")
    assert res_crm.status_code == 200
    assert "/media_29036565/" not in res_crm.text


def test_max_notify_rejects_bare_start_and_enforces_one_time_bind_token(anon_client):
    from core.security import create_max_notify_bind_token

    test_store = get_store("test")
    glad_store = get_store("gladkaya")
    prev_test_ids = test_store.get_setting("max_admin_chat_ids", "")
    prev_glad_ids = glad_store.get_setting("max_admin_chat_ids", "")
    prev_nonces = test_store.get_setting("max_notify_used_bind_nonces", "{}")

    try:
        test_store.set_setting("max_admin_chat_ids", "13649703")
        glad_store.set_setting("max_admin_chat_ids", "111222")
        test_store.set_setting("max_notify_used_bind_nonces", "{}")

        with patch("services.maxbot_service.send_max_notify_message"):
            # 1. Голый /start gladkaya, /start test и bot_started без токена запрещены
            for payload in (
                {"chat": {"id": "777001"}, "from": {"id": "777001", "display_name": "Evil"}, "text": "/start gladkaya"},
                {"chat": {"id": "777002"}, "from": {"id": "777002", "display_name": "Evil"}, "text": "/start test"},
                {"update_type": "bot_started", "chat": {"id": "777003"}, "from": {"id": "777003", "display_name": "Evil"}},
            ):
                res = anon_client.post("/api/maxbot/notify/webhook", json=payload)
                assert res.status_code == 200
                assert res.json()["status"] == "forbidden"

            assert "777001" not in (glad_store.get_setting("max_admin_chat_ids", "") or "")
            assert "777002" not in (test_store.get_setting("max_admin_chat_ids", "") or "")

            # 2. Истекший и подделанный токен отклоняются
            expired_token = create_max_notify_bind_token("test", ttl_seconds=-10)
            res_exp = anon_client.post(
                "/api/maxbot/notify/webhook",
                json={"chat": {"id": "777004"}, "from": {"id": "777004"}, "text": f"/start {expired_token}"},
            )
            assert res_exp.json()["status"] == "forbidden"
            assert "777004" not in (test_store.get_setting("max_admin_chat_ids", "") or "")

            res_tamper = anon_client.post(
                "/api/maxbot/notify/webhook",
                json={"chat": {"id": "777005"}, "from": {"id": "777005"}, "text": "/start bind_ZmFrZQ_0000"},
            )
            assert res_tamper.json()["status"] == "forbidden"

            # 3. Валидный одноразовый токен привязывает пользователя, повторное использование блокируется
            valid_token = create_max_notify_bind_token("test", ttl_seconds=900)
            res_ok = anon_client.post(
                "/api/maxbot/notify/webhook",
                json={"chat": {"id": "888999"}, "from": {"id": "888999", "display_name": "Мастер"}, "text": f"/start {valid_token}"},
            )
            assert res_ok.status_code == 200
            assert res_ok.json()["status"] == "ok"
            assert res_ok.json()["action"] == "bound_tenant"
            assert "888999" in (test_store.get_setting("max_admin_chat_ids", "") or "")

            res_replay = anon_client.post(
                "/api/maxbot/notify/webhook",
                json={"chat": {"id": "777006"}, "from": {"id": "777006", "display_name": "Replay"}, "text": f"/start {valid_token}"},
            )
            assert res_replay.status_code == 200
            assert res_replay.json()["status"] == "forbidden"
            assert res_replay.json()["reason"] == "bind_token_already_used"
            assert "777006" not in (test_store.get_setting("max_admin_chat_ids", "") or "")
    finally:
        test_store.set_setting("max_admin_chat_ids", prev_test_ids)
        glad_store.set_setting("max_admin_chat_ids", prev_glad_ids)
        test_store.set_setting("max_notify_used_bind_nonces", prev_nonces)


def test_max_notify_blocks_unauthorized_admin_actions_and_substring_trap(anon_client):
    test_store = get_store("test")
    glad_store = get_store("gladkaya")
    prev_test_ids = test_store.get_setting("max_admin_chat_ids", "")
    prev_glad_ids = glad_store.get_setting("max_admin_chat_ids", "")

    b_test = None
    b_glad = None
    paused_sid = "maxbot_pause_sec_test"
    try:
        test_store.set_setting("max_admin_chat_ids", "13649703")
        glad_store.set_setting("max_admin_chat_ids", "999111")

        b_test = test_store.add_booking(
            client_name="Тест Клиент",
            client_phone="79990001234",
            service_name="Пилинг",
            booking_date="2026-12-20",
            booking_time="12:00",
            status="new",
            tenant_id=1,
        )
        b_glad = glad_store.add_booking(
            client_name="Гладкая Клиент",
            client_phone="79990005678",
            service_name="Чистка",
            booking_date="2026-12-20",
            booking_time="14:00",
            status="new",
            tenant_id=1,
        )
        test_store.save_session_state(paused_sid, {"ai_paused": True, "session_active": True})

        with patch("services.maxbot_service.send_max_notify_message"), \
             patch("requests.post", return_value=MagicMock(status_code=200)):
            # Неавторизованный user_id (777777) и ловушка подстроки (1364 входит в "13649703")
            for bad_uid in (777777, 1364):
                for cb_payload in (
                    f"booking_done_{b_test}",
                    f"booking_noshow_{b_test}",
                    "proactive_send_test_1",
                ):
                    res = anon_client.post(
                        "/api/maxbot/notify/webhook",
                        json={
                            "update_type": "message_callback",
                            "callback": {
                                "callback_id": f"cb_{bad_uid}_{cb_payload}",
                                "payload": cb_payload,
                                "user": {"id": bad_uid, "name": "Stranger"},
                            },
                        },
                    )
                    assert res.status_code == 200
                    assert res.json()["status"] == "forbidden"

                res_unpause = anon_client.post(
                    "/api/maxbot/notify/webhook",
                    json={"chat": {"id": str(bad_uid)}, "from": {"id": str(bad_uid)}, "text": "/unpause"},
                )
                assert res_unpause.status_code == 200
                assert res_unpause.json()["status"] == "forbidden"

            assert test_store.get_booking_by_id(b_test)["status"] == "new"
            assert test_store.get_session_state(paused_sid).get("ai_paused") is True

            # Изоляция тенантов: админ test (13649703) не может закрыть бронь gladkaya
            res_cross = anon_client.post(
                "/api/maxbot/notify/webhook",
                json={
                    "update_type": "message_callback",
                    "callback": {
                        "callback_id": "cb_cross_tenant",
                        "payload": f"booking_done_{b_glad}",
                        "user": {"id": 13649703, "name": "TestAdmin"},
                    },
                },
            )
            assert res_cross.status_code == 200
            assert res_cross.json()["status"] != "ok"
            assert glad_store.get_booking_by_id(b_glad)["status"] == "new"
    finally:
        if b_test is not None:
            test_store.bookings.delete_booking(b_test)
        if b_glad is not None:
            glad_store.bookings.delete_booking(b_glad)
        test_store.clear_session(paused_sid)
        test_store.set_setting("max_admin_chat_ids", prev_test_ids)
        glad_store.set_setting("max_admin_chat_ids", prev_glad_ids)


def test_maxbot_webhooks_fail_closed_in_production(anon_client, monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("MAXBOT_WEBHOOK_SECRET", raising=False)

    assert anon_client.post("/api/maxbot/test/webhook", json={}).status_code == 503
    assert anon_client.post("/api/maxbot/notify/webhook", json={}).status_code == 503
