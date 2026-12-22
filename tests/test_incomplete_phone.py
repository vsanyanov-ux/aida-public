import pytest
from core.phone_utils import normalize_phone, is_valid_phone
from core.adk_callbacks import before_tool_callback
from services.order_service import validate_order_data
from services.dialog_engine import _assemble_turn_context
from agent_manager import agent_manager
from database import get_store


def test_normalize_incomplete_phone_starts_with_7_or_8():
    """
    Регрессионный тест: ввод неполного номера (10 цифр с 7 или 8, например 7989112233).
    normalize_phone НЕ ДОЛЖЕН приписывать спереди 7, превращая в '77989112233'.
    """
    raw_10_digits_7 = "7989112233"
    raw_10_digits_8 = "8989112233"

    norm_7 = normalize_phone(raw_10_digits_7)
    norm_8 = normalize_phone(raw_10_digits_8)

    assert norm_7 == "7989112233", f"Expected '7989112233', got '{norm_7}'"
    assert norm_8 == "8989112233", f"Expected '8989112233', got '{norm_8}'"

    # Проверяем, что оба неполных номера считаются невалидными
    assert is_valid_phone(norm_7) is False
    assert is_valid_phone(norm_8) is False
    # Несуществующий префикс 779... также должен блокироваться
    assert is_valid_phone("77989112233") is False


def test_normalize_valid_10_digit_mobile_starts_with_9():
    """
    10 цифр, начинающихся с 9 (без кода страны), корректно дополняются префиксом 7.
    """
    valid_10_mobile = "9891122334"
    norm = normalize_phone(valid_10_mobile)
    assert norm == "79891122334"
    assert is_valid_phone(norm) is True


def test_before_tool_callback_blocks_incomplete_phone():
    """
    ADK callback before_tool_callback обязан блокировать вызов инструмента с неполным телефоном 7989112233.
    """
    res = before_tool_callback(
        tool_name="book_cabinet_appointment",
        tool_args={
            "client_name": "Ирина",
            "phone": "7989112233",
            "service": "Пилинг",
            "appointment_time": "2026-11-24 14:00"
        },
        session_id="test_sess_incomplete_phone",
        business_type="gladkaya"
    )
    assert res.proceed is False
    assert "Некорректный номер телефона" in res.error_message or "не хватает цифр" in res.error_message


def test_validate_order_data_rejects_incomplete_phone():
    """
    validate_order_data обязан отклонять заказ с неполным телефоном (10 цифр, начинающихся с 7 или 8).
    """
    order = {
        "client_name": "Ирина",
        "phone": "7989112233",
        "service": "Чистка лица",
        "booking_time": "2026-11-24 14:00"
    }
    is_valid, msg = validate_order_data(order, "gladkaya")
    assert is_valid is False
    assert "не хватает цифр" in msg or "некорректно" in msg or "телефон" in msg.lower()


def test_assemble_turn_context_detects_incomplete_phone():
    """
    Если клиент вводит 10-значный номер с 7 (например 7989112233),
    в контекст диалога должен быть добавлен системный фидбек о неполном номере.
    """
    store = get_store("gladkaya")
    sid = "test_incomplete_phone_turn"
    store.clear_session(sid)
    agent = agent_manager.get_agent("gladkaya")

    ctx, phone, name = _assemble_turn_context(
        session_id=sid,
        user_message="7989112233",
        business_type="gladkaya",
        agent=agent,
        active_store=store,
        session_state={},
        sender_phone="",
        client_name="Ирина"
    )

    assert "не хватает" in ctx.lower() or "неполный номер" in ctx.lower()
    # Телефон НЕ должен быть признан валидным
    assert phone != "77989112233"
    assert phone != "7989112233"
    store.clear_session(sid)
