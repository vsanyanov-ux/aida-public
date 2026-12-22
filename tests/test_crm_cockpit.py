# -*- coding: utf-8 -*-
"""
Тесты для модуля CRM Live Pilot Cockpit:
- Сводка сессий (summary)
- Лента сессий с классификацией сотрудников (feed)
- 1-Click Flywheel Correction
- Переключение состояния паузы ИИ
"""

from pathlib import Path
import sys
import pytest
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from main import app
from core.db.store import get_store
from core.security import create_session_token


@pytest.fixture
def client():
    c = TestClient(app)
    c.cookies.set(
        "crm_session",
        create_session_token(user_id=1, username="gladkaya", role="admin", business_type="gladkaya")
    )
    c.cookies.set("csrf_token", "test_csrf_token_cockpit")
    c.headers["X-CSRF-Token"] = "test_csrf_token_cockpit"
    return c


def test_cockpit_summary(client):
    """Проверка сводки сессий по тенантам и ролям."""
    res = client.get("/api/crm/cockpit/summary")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "success"
    assert "total_sessions" in data
    assert "attention_count" in data
    assert "paused_count" in data
    assert "tenants" in data
    assert "gladkaya" in data["tenants"]
    assert "test" in data["tenants"]


def test_cockpit_feed(client):
    """Проверка ленты сессий диалогов."""
    # 1. Создаем тестовую сессию с MaxBot и флагом Handover (чтобы она была в топе Attention)
    store = get_store("gladkaya")
    sid = "maxbot_test_pilot_79998887766"
    store.save_session_state(sid, {
        "channel": "maxbot",
        "client_name": "Екатерина Тест",
        "phone": "79998887766",
        "handover_active": True,
        "ai_paused": False
    })
    store.save_session_messages(sid, [
        {"role": "user", "text": "Здравствуйте, сколько стоит консультация?"},
        {"role": "assistant", "text": "Здравствуйте! Консультация стоит 1500 руб."}
    ])

    res = client.get("/api/crm/cockpit/feed?business_type=gladkaya&filter_status=attention")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "success"
    assert "items" in data

    # Находим созданную сессию
    found = next((item for item in data["items"] if item["session_id"] == sid), None)
    assert found is not None
    assert found["employee_role"] == "receptionist"
    assert "Ресепшионист" in found["employee_label"]
    assert found["status"] == "attention"


def test_cockpit_flywheel_quick_correction(client):
    """Проверка 1-Click сохранения исправления в Few-Shot базу."""
    payload = {
        "session_id": "max_personal_test_cockpit_123",
        "business_type": "gladkaya",
        "user_query": "Можно ли загорать после пилинга?",
        "bot_response": "Да, можно немного позагорать.",
        "correction": "Категорически нельзя загорать минимум 14 дней после пилинга, обязательно наносите SPF 50!",
        "tag": "unit_test_cockpit"
    }

    res = client.post("/api/crm/cockpit/flywheel-correct", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "success"
    assert data["example_id"] is not None

    # Проверяем, что пример попал в базу
    store = get_store("gladkaya")
    ex = store.few_shot.get_example(data["example_id"])
    assert ex is not None
    assert "SPF 50" in ex["ideal_response"]


def test_cockpit_toggle_ai(client):
    """Проверка переключения паузы ИИ через Cockpit."""
    store = get_store("gladkaya")
    sid = "test_toggle_sid_4455"
    store.save_session_state(sid, {"ai_paused": False, "channel": "whatsapp"})

    # Ставим на паузу
    res = client.post("/api/crm/cockpit/toggle-ai", json={
        "session_id": sid,
        "business_type": "gladkaya",
        "ai_paused": True
    })
    assert res.status_code == 200
    st = store.get_session_state(sid)
    assert st.get("ai_paused") is True

    # Снимаем с паузы
    res2 = client.post("/api/crm/cockpit/toggle-ai", json={
        "session_id": sid,
        "business_type": "gladkaya",
        "ai_paused": False
    })
    assert res2.status_code == 200
    st2 = store.get_session_state(sid)
    assert st2.get("ai_paused") is False


def test_cockpit_forbidden_for_master():
    """Проверка запрета доступа к Cockpit для обычных мастеров (role=master)."""
    c = TestClient(app)
    c.cookies.set(
        "crm_session",
        create_session_token(user_id=2, username="alexandra", role="master", business_type="test")
    )
    c.cookies.set("csrf_token", "test_csrf_token_cockpit")
    c.headers["X-CSRF-Token"] = "test_csrf_token_cockpit"

    res = c.get("/api/crm/cockpit/summary")
    assert res.status_code == 403
    assert "только администраторам" in res.json().get("detail", "")


def test_admin_login_and_cockpit_access(monkeypatch):
    """Проверка входа под учеткой admin с настроенным стойким паролем и доступа к Cockpit."""
    monkeypatch.setenv("ADMIN_CRM_PASSWORD", "CockpitStrongPass!2026")
    c = TestClient(app)
    login_res = c.post("/api/auth/login", json={"username": "admin", "password": "CockpitStrongPass!2026"})
    assert login_res.status_code == 200
    login_data = login_res.json()
    assert login_data["status"] == "success"
    assert login_data["user"]["role"] == "admin"
    assert login_data["user"]["username"] == "admin"

    # Проверяем, что полученная кука сессии дает доступ к Cockpit
    session_token = login_data["token"]
    c.cookies.set("crm_session", session_token)
    c.cookies.set("csrf_token", "test_csrf_token")
    c.headers["X-CSRF-Token"] = "test_csrf_token"

    res = c.get("/api/crm/cockpit/summary")
    assert res.status_code == 200
    assert res.json()["status"] == "success"


def test_reactivation_clients_and_stats_multitenant_for_admin(client):
    """Проверка мульти-тенантного списка клиентов и статистики для Cockpit."""
    # 1. Запрос клиентов для всех кабинетов (all)
    res_all = client.get("/api/reactivation/clients?business_type=all")
    assert res_all.status_code == 200
    clients_all = res_all.json()
    assert len(clients_all) >= 200
    # Проверяем наличие меток тенантов и ролей
    has_gladkaya = any(c.get("business_type") == "gladkaya" for c in clients_all)
    has_test = any(c.get("business_type") == "test" for c in clients_all)
    assert has_gladkaya and has_test
    assert all("employee_role" in c for c in clients_all)

    # 2. Запрос только для Татьяны (gladkaya)
    res_glad = client.get("/api/reactivation/clients?business_type=gladkaya")
    assert res_glad.status_code == 200
    clients_glad = res_glad.json()
    assert len(clients_glad) > 0
    assert all(c.get("business_type") == "gladkaya" for c in clients_glad)

    # 3. Запрос только для Александры (test)
    res_test = client.get("/api/reactivation/clients?business_type=test")
    assert res_test.status_code == 200
    clients_test = res_test.json()
    assert len(clients_test) > 0
    assert all(c.get("business_type") == "test" for c in clients_test)

    # 4. Проверка сводной статистики (all vs gladkaya)
    stats_all = client.get("/api/reactivation/stats?business_type=all").json()
    stats_glad = client.get("/api/reactivation/stats?business_type=gladkaya").json()
    assert stats_all["total_clients"] >= stats_glad["total_clients"]


