# -*- coding: utf-8 -*-
"""
Тесты Фазы 3 (152-ФЗ и наблюдаемость):
1. Фильтр логирования PIIRedactionFilter + redact_dict_pii.
2. Отсутствие сырых ПДн/payload в логах вебхуков.
3. Сквозное маскирование в Arize Phoenix / OpenTelemetry (annotate_current_span, propagate_attributes, SpanProcessor).
4. Журнал аудита доступа к ПДн (audit_logs): запись и RBAC (admin only).
5. Обезличивание клиента по 152-ФЗ (POST /api/clients/{id}/anonymize).
6. Политика ретеншна (services/retention_service.py + POST /api/admin/retention/run).
7. Защита от утечки внутренних исключений str(e) в ответах API.
"""

import logging
import pytest
from fastapi.testclient import TestClient

import main
from core.db.store import get_store
from core.pii_guard import PIIRedactionFilter, redact_dict_pii
from core.security import create_session_token
from metrics import _create_pii_span_processor, annotate_current_span, propagate_attributes
from services.retention_service import cleanup_store_retention


@pytest.fixture
def admin_client():
    c = TestClient(main.app)
    token = create_session_token(user_id=1, username="gladkaya", role="admin", business_type="gladkaya")
    c.cookies.set("crm_session", token)
    c.cookies.set("csrf_token", "test_csrf_token_admin")
    c.headers["X-CSRF-Token"] = "test_csrf_token_admin"
    return c


@pytest.fixture
def master_client():
    c = TestClient(main.app)
    token = create_session_token(user_id=2, username="test", role="master", business_type="test")
    c.cookies.set("crm_session", token)
    c.cookies.set("csrf_token", "test_csrf_token_master")
    c.headers["X-CSRF-Token"] = "test_csrf_token_master"
    return c


def test_pii_log_filter_redacts_phones_emails_and_names():
    flt = PIIRedactionFilter()
    record = logging.LogRecord(
        name="ai_admin.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Клиент %s позвонил с +7 (951) 828-81-97, email: client@example.com, Имя: Мария Иванова",
        args=("Анна",),
        exc_info=None,
    )
    assert flt.filter(record) is True
    rendered = record.getMessage()
    assert "951" not in rendered
    assert "client@example.com" not in rendered
    assert "Мария Иванова" not in rendered
    assert "[REDACTED_PHONE]" in rendered
    assert "[REDACTED_EMAIL]" in rendered
    assert "[REDACTED_NAME]" in rendered

    nested = redact_dict_pii(
        {
            "phone": "79518288197",
            "first_name": "Иван",
            "meta": {"note": "Звонить на 89508402038"},
        }
    )
    assert nested["phone"] == "[REDACTED]"
    assert nested["first_name"] == "[REDACTED]"
    assert "89508402038" not in nested["meta"]["note"]


def test_webhook_logs_do_not_dump_raw_payloads(caplog, monkeypatch):
    anon = TestClient(main.app)
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "tg-sec")
    monkeypatch.setenv("BRIDGE_WEBHOOK_SECRET", "br-sec")
    monkeypatch.setenv("TELEPHONY_WEBHOOK_TOKEN", "tel-sec")

    with caplog.at_level(logging.INFO):
        anon.post(
            "/api/telegram/gladkaya/webhook",
            headers={"X-Telegram-Bot-Api-Secret-Token": "tg-sec"},
            json={
                "update_id": 777111,
                "message": {
                    "chat": {"id": 999999},
                    "from": {"first_name": "СекретноеИмя"},
                    "text": "СекретныйТекстСообщения +79518288197",
                },
            },
        )
        anon.post(
            "/api/whatsapp/gladkaya/webhook",
            headers={"X-Bridge-Token": "br-sec"},
            json={
                "typeWebhook": "sessionStatusChanged",
                "status": "READY",
                "secretNote": "СекретныйТекстWhatsApp",
            },
        )
        anon.post(
            "/api/telephony/webhook?token=tel-sec",
            json={"phone": "+79518288197", "caller_name": "СекретныйЗвонящий", "event": "answered"},
        )

    joined_logs = "\n".join(r.getMessage() for r in caplog.records)
    assert "СекретныйТекстСообщения" not in joined_logs
    assert "СекретноеИмя" not in joined_logs
    assert "СекретныйТекстWhatsApp" not in joined_logs
    assert "СекретныйЗвонящий" not in joined_logs
    assert "9518288197" not in joined_logs


def test_otel_span_masking_and_processor():
    class FakeSpan:
        def __init__(self, initial_attrs=None):
            self.attributes = dict(initial_attrs or {})
            self._attributes = dict(initial_attrs or {})

        def is_recording(self):
            return True

        def set_attribute(self, k, v):
            self.attributes[k] = v
            self._attributes[k] = v

    processor = _create_pii_span_processor()
    assert processor is not None

    span = FakeSpan({"session.id": "whatsapp_79518288197@c.us", "custom.email": "a@b.ru"})
    processor.on_start(span)
    assert "79518288197" not in span.attributes["session.id"]
    assert "a@b.ru" not in span.attributes["custom.email"]

    from unittest.mock import patch

    fake_active = FakeSpan()
    with patch("opentelemetry.trace.get_current_span", return_value=fake_active):
        ok = annotate_current_span(
            input_value="Мой номер +7 951 828-81-97",
            output_value="Пишите на help@clinic.ru",
            session_id="whatsapp_79518288197@c.us",
            span_kind="CHAIN",
        )
        assert ok is True
        assert "951" not in fake_active.attributes["input.value"]
        assert "help@clinic.ru" not in fake_active.attributes["output.value"]
        assert "79518288197" not in fake_active.attributes["session.id"]

        with propagate_attributes(
            session_id="whatsapp_79518288197@c.us",
            metadata={"client_phone": "79518288197", "business_type": "gladkaya"},
        ):
            assert "79518288197" not in fake_active.attributes["session.id"]
            assert fake_active.attributes["metadata.client_phone"] == "[REDACTED]"


def test_audit_log_records_access_and_restricts_to_admin(admin_client, master_client):
    s = get_store("test")
    cid = s.clients.add_client(name="Тест Аудит", phone="79990001122")

    res_view = master_client.get(f"/api/clients/{cid}/card")
    assert res_view.status_code == 200

    # Обычный мастер не может читать журнал аудита (403)
    assert master_client.get("/api/admin/audit-logs").status_code == 403

    # Админ видит события тенанта test (или gladkaya)
    res_audit = admin_client.get("/api/admin/audit-logs?business_type=test&action=client.view")
    assert res_audit.status_code == 200
    events = res_audit.json()["events"]
    assert any(e["action"] == "client.view" and str(cid) == str(e["target_id"]) for e in events)


def test_client_anonymization_152fz(admin_client):
    s = get_store("test")
    phone = "79998887766"
    cid = s.clients.add_client(
        name="Мария Петрова",
        phone=phone,
        skin_profile="Сухая кожа",
        home_care="Крем SPF 50",
        birth_date="1990-05-10",
        notes="Личная заметка",
    )
    s.bookings.add_booking(
        client_name="Мария Петрова",
        client_phone=phone,
        service_name="Пилинг",
        booking_date="2026-12-01",
        booking_time="12:00",
    )
    s.sessions.log_dialog_message(f"whatsapp_{phone}@c.us", "user", "Привет", client_phone=phone)

    res = admin_client.post(f"/api/clients/{cid}/anonymize?business_type=test")
    assert res.status_code == 200
    body = res.json()
    assert body["anonymized_label"] == f"Обезличенный клиент #{cid}"

    updated = s.clients.get_client_by_id(cid)
    assert updated["name"] == f"Обезличенный клиент #{cid}"
    assert updated["phone"].startswith(f"anon_{cid}_")
    assert updated["skin_profile"] == ""
    assert updated["home_care"] == ""
    assert updated["birth_date"] == ""

    with s.db.connect() as conn:
        b_row = conn.execute("SELECT client_name, client_phone FROM bookings WHERE client_phone = ?", (phone,)).fetchone()
        assert b_row is None
        d_row = conn.execute("SELECT id FROM dialog_logs WHERE client_phone = ?", (phone,)).fetchone()
        assert d_row is None

    audit_events = s.audit.list_events(tenant_slug="test", action="client.anonymize")
    assert any(str(cid) == str(e["target_id"]) for e in audit_events)


def test_retention_cleanup_purges_old_records_only(admin_client, master_client):
    s = get_store("test")
    with s.db.connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO sessions (session_id, messages_json, updated_at) VALUES (?, '[]', datetime('now', '-250 days'))",
            ("old_sess_retention",),
        )
        conn.execute(
            "INSERT OR REPLACE INTO sessions (session_id, messages_json, updated_at) VALUES (?, '[]', datetime('now', '-5 days'))",
            ("fresh_sess_retention",),
        )
        conn.execute(
            "INSERT INTO dialog_logs (session_id, role, text, created_at) VALUES (?, 'user', 'old', datetime('now', '-250 days'))",
            ("old_sess_retention",),
        )
        conn.execute(
            "INSERT INTO dialog_feedback (session_id, user_query, bot_response, is_promoted_to_few_shot, created_at) VALUES (?, 'q1', 'a1', 0, datetime('now', '-250 days'))",
            ("old_sess_retention",),
        )
        conn.execute(
            "INSERT INTO dialog_feedback (session_id, user_query, bot_response, is_promoted_to_few_shot, created_at) VALUES (?, 'q2', 'a2', 1, datetime('now', '-250 days'))",
            ("old_sess_retention",),
        )
        conn.commit()

    stats = cleanup_store_retention(s, retention_days=180, audit_retention_days=365)
    assert stats["sessions_deleted"] >= 1
    assert stats["dialog_logs_deleted"] >= 1
    assert stats["feedback_deleted"] >= 1

    with s.db.connect() as conn:
        assert conn.execute("SELECT 1 FROM sessions WHERE session_id = 'old_sess_retention'").fetchone() is None
        assert conn.execute("SELECT 1 FROM sessions WHERE session_id = 'fresh_sess_retention'").fetchone() is not None
        assert conn.execute("SELECT 1 FROM dialog_feedback WHERE user_query = 'q2' AND is_promoted_to_few_shot = 1").fetchone() is not None

    assert master_client.post("/api/admin/retention/run").status_code == 403
    res_admin = admin_client.post("/api/admin/retention/run?retention_days=180")
    assert res_admin.status_code == 200
    assert res_admin.json()["status"] == "ok"


def test_internal_errors_do_not_leak_raw_exception(admin_client, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("SECRET_INTERNAL_SQL_PATH=/var/lib/db/secret.db")

    monkeypatch.setattr("api.reactivation.toggle_client_ai", boom)
    res = admin_client.post("/api/reactivation/chat/79990000000/toggle_ai?ai_paused=true")
    assert res.status_code == 500
    detail = res.json()["detail"]
    assert "SECRET_INTERNAL_SQL_PATH" not in detail
    assert "код ошибки:" in detail
