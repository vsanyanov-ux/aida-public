import pytest
from unittest.mock import MagicMock
from services.order_service import resolve_real_phone

def test_resolve_real_phone_prioritizes_chat_id():
    """Проверяет, что если сообщение пришло с конкретного WhatsApp chat_id (+79518288197@c.us),
    система НЕ подменяет его на чужой номер по имени 'Любовь'."""
    store = MagicMock()
    store.get_all_clients.return_value = [
        {"name": "Белитская Любовь", "phone": "79885449144"},
        {"name": "Денисова Любовь", "phone": "79518288197"},
    ]
    store.get_session_state.return_value = {}
    store.get_all_sessions.return_value = {}

    resolved = resolve_real_phone(
        chat_id="79518288197@c.us",
        client_name="Любовь",
        store=store
    )
    assert resolved == "79518288197", f"Ожидался номер из chat_id 79518288197, но получен {resolved}"

def test_resolve_real_phone_avoids_ambiguous_first_name_collision():
    """Проверяет, что если chat_id не содержит телефона (например 'user123'),
    а по одиночному имени 'Любовь' найдено несколько разных клиенток,
    система НЕ выбирает случайно первую попавшуюся во избежание коллизии."""
    store = MagicMock()
    store.get_all_clients.return_value = [
        {"name": "Белитская Любовь", "phone": "79885449144"},
        {"name": "Денисова Любовь", "phone": "79518288197"},
    ]
    store.get_session_state.return_value = {}
    store.get_all_sessions.return_value = {}

    resolved = resolve_real_phone(
        chat_id="user_non_phone_id",
        client_name="Любовь",
        store=store
    )
    assert resolved == "", f"При коллизии нескольких тёзок номер не должен подставляться вслепую, но получен {resolved}"

def test_resolve_real_phone_matches_exact_fullname():
    """Проверяет, что если передано Имя и Фамилия ('Белитская Любовь' или 'Денисова Любовь'),
    матчинг срабатывает точно на нужного клиента."""
    store = MagicMock()
    store.get_all_clients.return_value = [
        {"name": "Белитская Любовь", "phone": "79885449144"},
        {"name": "Денисова Любовь", "phone": "79518288197"},
    ]
    store.get_session_state.return_value = {}
    store.get_all_sessions.return_value = {}

    res1 = resolve_real_phone(client_name="Белитская Любовь", store=store)
    assert res1 == "79885449144"

    res2 = resolve_real_phone(client_name="Денисова Любовь", store=store)
    assert res2 == "79518288197"

def test_resolve_real_phone_vladimir_priority():
    """Проверяет, что специальное системное правило для Владимира Аньянова сохраняется."""
    store = MagicMock()
    store.get_all_clients.return_value = []
    store.get_session_state.return_value = {}
    store.get_all_sessions.return_value = {}

    res = resolve_real_phone(client_name="Владимир", store=store)
    assert res == "79001312982"
