"""Регрессионный тест автоподстановки телефона в order_data из истории диалога."""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from services.dialog.guardrails import _apply_dialog_guardrails


def test_guardrails_autofills_phone_from_session_messages(monkeypatch):
    """Если LLM вернула order_data с пустым phone, но клиент писал номер в чате — он должен подставиться."""
    # Мокаем validate_order_data, чтобы проверить, какой phone в него передался
    captured = {}

    def fake_validate(order_data, business_type):
        captured["phone"] = order_data.get("phone")
        return True, "OK"

    monkeypatch.setattr("services.dialog.guardrails.validate_order_data", fake_validate)
    monkeypatch.setattr("services.dialog.guardrails.resolve_real_phone", lambda **kwargs: "")

    session_messages = [
        {"role": "user", "text": "Хочу на пилинг завтра в 15:00"},
        {"role": "assistant", "text": "Подскажите ваше имя и телефон"},
        {"role": "user", "text": "Игорь +79161234822"},
    ]
    order_data = {
        "client_name": "Игорь",
        "phone": "",
        "service": "Всесезонный пилинг",
        "booking_time": "2026-11-28 15:00",
    }

    _ai_raw, updated_order, _cleaned = _apply_dialog_guardrails(
        session_id="test_sess_phone_autofill",
        user_message="Игорь +79161234822",
        ai_raw_reply="Записала вас! [ORDER_JSON]{\"phone\":\"\"}[/ORDER_JSON]",
        order_data=order_data,
        cleaned_reply="Записала вас!",
        business_type="gladkaya",
        sender_phone="",
        chat_id="sim_user_123",
        client_name="Игорь",
        session_messages=session_messages,
        active_store=None,
        trace_id="trace_test",
        additional_context="",
    )

    assert captured.get("phone") == "79161234822"
    assert updated_order.get("phone") == "79161234822"
