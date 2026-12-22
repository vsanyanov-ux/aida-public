import asyncio
from datetime import timedelta
from unittest.mock import patch

from core.utils import get_msk_now
from database import get_store
from services.chat_service import check_booking_slot_availability
from services.dialog_engine import (
    build_client_crm_context,
    build_proactive_schedule_context,
    _check_slot_with_reflection,
    _invoke_llm_and_slots,
)
from agent_manager import agent_manager


def _tomorrow_str() -> str:
    return (get_msk_now() + timedelta(days=1)).strftime("%Y-%m-%d")


def test_booking_slot_free_after_deletion_and_explicit_booking_date():
    store = get_store("gladkaya")
    session_id = "test_anna_slot_after_delete"
    store.clear_session(session_id)

    tomorrow = _tomorrow_str()
    today = get_msk_now().strftime("%Y-%m-%d")

    # 1. Имитируем устаревший checked_date=today в session_state (где 14:00 может быть в прошлом/занято)
    store.save_session_state(session_id, {"checked_date": today, "checked_time": "14:00"})

    # 2. Создаем записи для Анны на завтра на 12:00 и 14:00, затем удаляем их
    b1 = store.add_booking("Анна", "79180001122", "Чистка лица", tomorrow, "12:00")
    b2 = store.add_booking("Анна", "79180001122", "Пилинг", tomorrow, "14:00")
    assert store.delete_booking(b1) is True
    assert store.delete_booking(b2) is True

    # 3. Проверяем, что слоты на завтра (переданные через booking_date + время) свободны
    is_free_12, fb_12 = check_booking_slot_availability(
        session_id,
        {"client_name": "Анна", "phone": "79180001122", "booking_date": tomorrow, "booking_time": "12:00"},
        "gladkaya",
    )
    is_free_14, fb_14 = check_booking_slot_availability(
        session_id,
        {"client_name": "Анна", "phone": "79180001122", "booking_date": tomorrow, "booking_time": "14:00"},
        "gladkaya",
    )
    assert is_free_12 is True and fb_12 is None
    assert is_free_14 is True and fb_14 is None

    store.clear_session(session_id)


def test_proactive_schedule_keeps_date_from_recent_messages():
    store = get_store("gladkaya")
    agent = agent_manager.get_agent("gladkaya")
    target_dt = get_msk_now() + timedelta(days=4)
    target_str = target_dt.strftime("%Y-%m-%d")
    months_ru = ["", "января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"]
    date_phrase = f"{target_dt.day} {months_ru[target_dt.month]}"

    ctx = build_proactive_schedule_context(
        agent=agent,
        business_type="gladkaya",
        store=store,
        user_message="Давайте на 14:00",
        session_messages=[
            {"role": "user", "text": f"Хочу записаться на {date_phrase}"},
            {"role": "assistant", "text": f"На {date_phrase} есть свободные окна: 12:00, 14:00."},
        ],
    )
    assert date_phrase in ctx


def test_system_feedback_not_persisted_and_filtered_from_llm_history():
    store = get_store("gladkaya")
    session_id = "test_anna_no_stale_feedback"
    store.clear_session(session_id)

    # Имитируем устаревший <system_feedback> в БД от предыдущей версии
    store.save_session_messages(
        session_id,
        [
            {"role": "user", "text": "Запишите на 14:00"},
            {"role": "user", "text": "<system_feedback>выбранное время 14:00 УЖЕ ЗАНЯТО</system_feedback>"},
            {"role": "assistant", "text": "К сожалению, 14:00 занято."},
        ],
    )

    captured_histories = []

    def fake_llm(api_key, folder_id, history, business_type, **kwargs):
        captured_histories.append(list(history))
        return "Записала вас на 14:00!"

    with patch("services.dialog_engine.call_yandex_gpt", side_effect=fake_llm), \
         patch("services.chat_service.call_yandex_gpt", side_effect=fake_llm):
        reply, msgs, is_err = _invoke_llm_and_slots(
            session_id=session_id,
            user_message="А сейчас на 14:00 можно?",
            business_type="gladkaya",
            channel="whatsapp",
            trace_id="trace-1",
            additional_context=None,
            active_store=store,
        )

    assert is_err is False
    assert captured_histories, "LLM должен быть вызван"
    for msg in captured_histories[0]:
        assert not str(msg.get("text", "")).startswith("<system_feedback>"), "Устаревший <system_feedback> не должен попадать в LLM"

    # Проверяем _check_slot_with_reflection при конфликте: <system_feedback> не должен сохраняться в БД
    agent = agent_manager.get_agent("gladkaya")
    with patch("services.dialog_engine.check_booking_slot_availability", return_value=(False, "<system_feedback>Занято</system_feedback>")), \
         patch("services.dialog_engine.call_yandex_gpt", return_value="Выберите другое время"):
        _check_slot_with_reflection(
            session_id=session_id,
            ai_raw_reply="Записала! [ORDER_JSON]{\"booking_time\":\"14:00\"}[/ORDER_JSON]",
            order_data={"booking_time": "14:00"},
            business_type="gladkaya",
            agent=agent,
            session_messages=msgs,
            active_store=store,
            trace_id="trace-2",
            additional_context=None,
        )

    saved_after = store.get_session_messages(session_id)
    assert not any(
        str(m.get("text", "")).strip() == "<system_feedback>Занято</system_feedback>"
        for m in saved_after
    ), "Новый <system_feedback> не должен сохраняться в session_messages в БД"

    store.clear_session(session_id)


def test_crm_context_explicitly_shows_no_active_bookings():
    store = get_store("gladkaya")
    ctx = build_client_crm_context(
        store=store,
        sender_phone="79180009988",
        client_name="Анна",
        business_type="gladkaya",
    )
    assert "нет действующих записей" in ctx.lower()


def test_cancelled_booking_marked_in_crm_context_and_order_json_stripped_from_history():
    store = get_store("gladkaya")
    session_id = "test_anna_cancelled_friday"
    store.clear_session(session_id)
    phone = "79180007766"

    with store._get_conn() as conn:
        conn.execute("DELETE FROM bookings WHERE client_phone = ?", (phone,))
        conn.commit()

    bid = store.add_booking("Анна", phone, "Классический пилинг", "2026-11-20", "18:00")
    store.update_booking_status(bid, "cancelled")

    ctx = build_client_crm_context(
        store=store,
        sender_phone=phone,
        client_name="Анна",
        business_type="gladkaya",
    )
    assert "отменена в crm" in ctx.lower()
    assert "18:00" in ctx

    store.save_session_messages(
        session_id,
        [
            {"role": "assistant", "text": "Записываю вас на 18:00!\n[ORDER_JSON]{\"booking_time\":\"2026-11-20 18:00\"}[/ORDER_JSON]"},
        ],
    )
    captured = []

    def fake_llm(api_key, folder_id, history, business_type, **kwargs):
        captured.append(list(history))
        return "Какое время вам удобно?"

    with patch("services.dialog_engine.call_yandex_gpt", side_effect=fake_llm), \
         patch("services.chat_service.call_yandex_gpt", side_effect=fake_llm):
        _invoke_llm_and_slots(
            session_id=session_id,
            user_message="Хочу записаться на пятницу",
            business_type="gladkaya",
            channel="whatsapp",
            trace_id="trace-3",
            additional_context=None,
            active_store=store,
        )

    assert captured and "[ORDER_JSON]" not in captured[0][0]["text"]
    with store._get_conn() as conn:
        conn.execute("DELETE FROM bookings WHERE id = ?", (bid,))
        conn.commit()
    store.clear_session(session_id)


def test_broadcast_reset_index_isolates_old_bookings_from_llm_history():
    store = get_store("gladkaya")
    session_id = "test_anna_broadcast_reset"
    store.clear_session(session_id)

    store.save_session_messages(
        session_id,
        [
            {"role": "assistant", "text": "Отлично, Анна! Записываю вас в пятницу, 20 ноября, в 18:00."},
            {"role": "assistant", "text": "Здравствуйте, Анна! 🔥 Акция недели: классический пилинг — 2 500 ₽"},
        ],
    )
    store.save_session_state(session_id, {"broadcast_reset_index": 1})

    captured = []

    def fake_llm(api_key, folder_id, history, business_type, **kwargs):
        captured.append(list(history))
        return "Расскажу про пилинг!"

    with patch("services.dialog_engine.call_yandex_gpt", side_effect=fake_llm), \
         patch("services.chat_service.call_yandex_gpt", side_effect=fake_llm):
        _invoke_llm_and_slots(
            session_id=session_id,
            user_message="А какие есть побочные эффекты?",
            business_type="gladkaya",
            channel="whatsapp",
            trace_id="trace-4",
            additional_context=None,
            active_store=store,
        )

    assert captured
    texts = [m["text"] for m in captured[0]]
    assert not any("18:00" in t for t in texts), "Старая запись до рассылки не должна попадать в контекст LLM"
    assert any("Акция недели" in t for t in texts)
    store.clear_session(session_id)
