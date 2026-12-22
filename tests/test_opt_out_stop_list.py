import pytest
from unittest.mock import patch

from services.campaign_manager import (
    is_opt_out_message,
    is_client_opted_out,
    mark_client_opted_out,
    _run_campaign_thread,
)


class _DummyStore:
    def __init__(self, clients=None, states=None, messages=None):
        self.clients = clients or []
        self.states = states or {}
        self.messages = messages or {}
        self.updated_notes = {}

    def get_all_clients(self):
        return list(self.clients)

    def get_client_by_phone(self, phone, tenant_id=None):
        digits = "".join(c for c in str(phone) if c.isdigit())[-10:]
        for c in self.clients:
            c_digits = "".join(ch for ch in str(c.get("phone", "")) if ch.isdigit())[-10:]
            if c_digits == digits:
                return c
        return None

    def update_client(self, client_id, notes=None, **kwargs):
        for c in self.clients:
            if c["id"] == client_id:
                if notes is not None:
                    c["notes"] = notes
                    self.updated_notes[client_id] = notes
                return True
        return False

    def get_session_state(self, session_id):
        return dict(self.states.get(session_id, {}))

    def save_session_state(self, session_id, state):
        self.states[session_id] = dict(state)

    def get_session_messages(self, session_id):
        return list(self.messages.get(session_id, []))

    def save_session_messages(self, session_id, msgs):
        self.messages[session_id] = list(msgs)


def test_is_opt_out_message_positive_and_negative():
    assert is_opt_out_message("стоп")
    assert is_opt_out_message("Стоп!")
    assert is_opt_out_message("«стоп»")
    assert is_opt_out_message("STOP")
    assert is_opt_out_message("Отпишите меня от рассылки")
    assert is_opt_out_message("Не пишите мне больше")

    assert not is_opt_out_message("Хочу записаться на чистку лица")
    assert not is_opt_out_message("Здравствуйте, сколько стоит пилинг?")


def test_mark_client_opted_out_is_idempotent():
    store = _DummyStore(clients=[{"id": 1, "name": "Марина", "phone": "79885303777", "notes": "VIP"}])
    sid = "whatsapp_79885303777@c.us"

    assert mark_client_opted_out(store, phone="79885303777", session_id=sid, reason="стоп")
    assert store.clients[0]["notes"] == "VIP [стоп]"
    assert store.states[sid]["unsubscribed"] is True
    assert store.states[sid]["ai_paused"] is True
    assert is_client_opted_out(store=store, phone="79885303777", session_state=store.states[sid])

    # Повторный вызов не дублирует тег
    mark_client_opted_out(store, phone="79885303777", session_id=sid, reason="стоп")
    assert store.clients[0]["notes"] == "VIP [стоп]"


def test_campaign_skips_paused_and_opted_out_without_resetting_pause():
    sid_paused = "whatsapp_79885303777@c.us"
    sid_active = "whatsapp_79281230001@c.us"
    store = _DummyStore(
        clients=[
            {"id": 1, "name": "Марина", "phone": "79885303777", "notes": ""},
            {"id": 2, "name": "Анна", "phone": "79281230001", "notes": ""},
        ],
        states={
            sid_paused: {"ai_paused": True, "session_active": True},
            sid_active: {"ai_paused": False},
        },
    )

    sent_to = []

    with (
        patch("database.get_store", return_value=store),
        patch("services.campaign_manager._enrich_clients_from_csv"),
        patch("services.whatsapp_service.send_whatsapp_message", side_effect=lambda cid, msg, **kwargs: sent_to.append(cid)),
        patch("time.sleep"),
    ):
        _run_campaign_thread(
            prompt="Тестовая рассылка",
            delay_sec=0.0,
            limit=0,
            target_phones=["79885303777", "79281230001"],
            business_type="gladkaya",
            raw_mode=True,
            include_footer=False,
            include_name=False,
        )

    assert sent_to == ["79281230001@c.us"]
    assert store.states[sid_paused]["ai_paused"] is True


def test_filter_campaign_clients_excludes_dummy_leads_and_empty_phones():
    from services.campaign_manager import _filter_campaign_clients

    clients = {
        "": {"name": "Без телефона", "phone": None, "notes": ""},
        "79997776655": {"name": "Тест", "phone": "79997776655", "notes": ""},
        "79998880011": {"name": "Лид со звонка (0011)", "phone": "79998880011", "notes": ""},
        "79051239988": {"name": "Лид со звонка (9988)", "phone": "79051239988", "notes": ""},
        "79281230001": {"name": "Анна", "phone": "79281230001", "notes": ""},
    }
    res = _filter_campaign_clients(clients)
    assert [c["phone"] for c in res] == ["79281230001"]


def test_mark_client_opted_out_with_real_sqlite_store(tmp_path):
    from core.db.store import SQLiteStore

    db_file = tmp_path / "test_optout.db"
    real_store = SQLiteStore(db_path=str(db_file))
    real_store.add_client(name="Марина", phone="79885303777", notes="Анкета")
    sid = "whatsapp_79885303777@c.us"

    assert mark_client_opted_out(real_store, phone="79885303777", session_id=sid, reason="стоп")
    client = real_store.get_client_by_phone("79885303777")
    assert client["notes"] == "Анкета [стоп]"
    assert is_client_opted_out(store=real_store, phone="79885303777")
