# -*- coding: utf-8 -*-
"""
tests/test_edge_cases_hardening.py — Комплексный регрессионный набор по итогам аудита edge cases (87b483ba):
1. Парсинг дат: «послезавтра» vs «завтра», «через N дней», «на 25 число», «Мне 35 лет, на 28 ноября»,
   перенос «с понедельника на вторник» / «не завтра, а в пятницу», переход года (январь в ноябре/декабре).
2. Парсинг времени: «12.11.2026 в 18:00» (не 12:11!), «на 18 00», «14.00», «14-30», «в 12», «9:00» -> «09:00».
3. Проактивное расписание на 7 дней вперёд + мультиивлечение нескольких дат + отсутствие хардкодов в промптах.
4. Курьерская доставка косметики не блокирует кресло мастера в расписании + работа exclude_phone.
5. ADK before_tool_callback проверяет занятость слота и по полю booking_time.
6. cancel_booking_by_ai и LocalCRMConnector.cancel_booking НИКОГДА не отменяют чужие брони и не портят completed-архив.
7. extract_cancel_json не срабатывает ложно на памятках («до визита отмените ретинол») и условных фразах.
8. Песочница AI_ADMIN_TEST_DB_DIR изолирует боевые файлы gladkaya.db и test.db при запуске pytest.
"""

import os
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from agent_manager import agent_manager
from core.adk_callbacks import before_tool_callback
from core.llm.parsing import extract_cancel_json as extract_cancel_json_modular
from llm import extract_cancel_json
from core.utils import (
    detect_past_or_invalid_date_in_text,
    extract_all_dates_from_text,
    extract_normalized_time,
    resolve_date_from_trial_time,
    validate_booking_date_range,
)
from database import get_store
from services.dialog_engine import build_proactive_schedule_context
from services.order_service import cancel_booking_by_ai
from services.slots_service import get_local_crm_slots


def test_poslezavtra_and_relative_offsets_not_shadowed_by_zavtra():
    fixed_now = datetime(2026, 11, 24, 11, 0, 0)  # Вторник, 24 ноября 2026
    with patch("core.utils.get_msk_now", return_value=fixed_now):
        assert resolve_date_from_trial_time("запишите на послезавтра в 14:00") == "2026-11-26"
        assert resolve_date_from_trial_time("запишите на завтра в 14:00") == "2026-11-25"
        assert resolve_date_from_trial_time("через 3 дня в 15:00") == "2026-11-27"
        assert resolve_date_from_trial_time("через пару дней") == "2026-11-26"
        assert resolve_date_from_trial_time("через неделю в 12:00") == "2026-12-01"
        assert resolve_date_from_trial_time("на 27 число в 16:00") == "2026-11-27"
        assert resolve_date_from_trial_time("на 28-е в 11:00") == "2026-11-28"
        # Число меньше сегодняшнего (24-го) -> следующий месяц (декабрь)
        assert resolve_date_from_trial_time("а на 3 число можно?") == "2026-12-03"


def test_reschedule_weekday_order_and_numbers_before_month():
    fixed_now = datetime(2026, 11, 24, 11, 0, 0)  # Вторник, 24 ноября 2026
    with patch("core.utils.get_msk_now", return_value=fixed_now):
        # "понедельника" длиннее "среду", но целевой день — среда!
        res1 = resolve_date_from_trial_time("Перенесите запись с понедельника на среду в 16:00")
        assert datetime.strptime(res1, "%Y-%m-%d").weekday() == 2

        res2 = resolve_date_from_trial_time("Я записан на понедельник в 11:00, можно перенести на четверг в 16:00?")
        assert datetime.strptime(res2, "%Y-%m-%d").weekday() == 3

        res3 = resolve_date_from_trial_time("Не завтра, а в пятницу на 12:00")
        assert datetime.strptime(res3, "%Y-%m-%d").weekday() == 4

        # Перед датой есть другие числа со словами ("35 лет", "2 подруги", "в 14 часов")
        assert resolve_date_from_trial_time("Мне 35 лет, запишите на 28 ноября в 15:00") == "2026-11-28"
        assert resolve_date_from_trial_time("В 14 часов 29 ноября") == "2026-11-29"


def test_new_year_rollover_january_bookings_in_november_december():
    fixed_now = datetime(2026, 11, 24, 11, 0, 0)
    with patch("core.utils.get_msk_now", return_value=fixed_now):
        # Январь без года в конце ноября — это будущий январь 2027, а не прошедший январь 2026!
        assert resolve_date_from_trial_time("Запишите на 10 января в 14:00") == "2027-01-10"
        assert resolve_date_from_trial_time("Запишите на 10.01 в 14:00") == "2027-01-10"

        is_valid, err_msg, iso_d = validate_booking_date_range("10 января в 14:00", max_days_ahead=180, business_type="gladkaya")
        assert is_valid is True, f"Январская запись ошибочно отклонена: {err_msg}"
        assert iso_d == "2027-01-10"

        is_inv, reason, _ = detect_past_or_invalid_date_in_text("Можно записаться на 10 января?", max_days_ahead=180)
        assert is_inv is False and reason is None

        # При этом недавно прошедшая дата (10 ноября при 24 ноября) по-прежнему определяется как past!
        is_inv_past, reason_past, _ = detect_past_or_invalid_date_in_text("Мне 30 лет, запишите на 10 ноября", max_days_ahead=180)
        assert is_inv_past is True and reason_past == "past"


def test_extract_normalized_time_formats_and_no_date_confusion():
    assert extract_normalized_time("12.11.2026 в 18:00") == "18:00"
    assert extract_normalized_time("Запишите на завтра на 18 00") == "18:00"
    assert extract_normalized_time("на пятницу в 14.00") == "14:00"
    assert extract_normalized_time("на среду в 14-30") == "14:30"
    assert extract_normalized_time("в пт в 12") == "12:00"
    assert extract_normalized_time("в сб на 10") == "10:00"
    assert extract_normalized_time("9:00") == "09:00"
    assert extract_normalized_time("в 15 часов") == "15:00"

    # Не должны ложно распознаваться как время:
    assert extract_normalized_time("Запишите на 12.11") is None
    assert extract_normalized_time("на 25 число") is None
    assert extract_normalized_time("крем с кислотами 3.8%") is None
    assert extract_normalized_time("курс на 10 процедур") is None

    # validate_booking_date_range сегодня в 13:00 НЕ должен путать сегодняшнюю дату 24.11.2026 с временем!
    fixed_now = datetime(2026, 12, 11, 13, 0, 0)  # 11.12.2026 13:00 (11.12 могло бы выглядеть как 11:12!)
    with patch("core.utils.get_msk_now", return_value=fixed_now):
        ok, msg, _ = validate_booking_date_range("11.12.2026 в 18:00", max_days_ahead=180)
        assert ok is True, f"Дата 11.12 была перепутана со временем 11:12: {msg}"


def test_proactive_schedule_full_week_and_multi_dates_and_clean_prompts():
    store = get_store("test")
    agent = agent_manager.get_agent("test")

    # 1. Даже без указания конкретного дня в сообщении расписание содержит все 7 дней недели
    ctx = build_proactive_schedule_context(
        agent=agent,
        business_type="test",
        store=store,
        user_message="Какие окошки есть на этой неделе?",
    )
    for wd_name in ("понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"):
        assert wd_name in ctx.lower(), f"День '{wd_name}' отсутствует в 7-дневном расписании!"

    # 2. Несколько дат за пределами 7 дней в одном сообщении подгружаются обе
    d1 = (datetime.now() + timedelta(days=12)).strftime("%Y-%m-%d")
    d2 = (datetime.now() + timedelta(days=18)).strftime("%Y-%m-%d")
    extracted = extract_all_dates_from_text(f"А свободно {d1} или {d2}?")
    assert d1 in extracted and d2 in extracted

    # 3. Ни в одном системном промпте нет захардкоженного запрета на вторник 18:00
    prompts_dir = Path(__file__).resolve().parent.parent / "prompts"
    for md_file in prompts_dir.glob("*.md"):
        content = md_file.read_text(encoding="utf-8").lower()
        assert "во вторник в 18:00 занято" not in content, f"Хардкод слота в {md_file.name}"
        assert "во вторник на 18:00 время уже занято" not in content, f"Хардкод слота в {md_file.name}"


def test_courier_delivery_does_not_block_procedure_slot_and_exclude_phone():
    store = get_store("test")
    future_date = (datetime.now() + timedelta(days=6)).strftime("%Y-%m-%d")

    b_deliv = store.add_booking(
        client_name="Клиент Доставка",
        client_phone="79007770001",
        service_name="AIVA Sebum Control Cream",
        booking_date=future_date,
        booking_time="12:00",
        status="new",
        notes="🚚 Яндекс Доставка: ул. Ленина, 15",
    )
    b_proc = store.add_booking(
        client_name="Клиент Чистка",
        client_phone="79007770002",
        service_name="Комбинированная чистка лица",
        booking_date=future_date,
        booking_time="15:00",
        status="confirmed",
        notes="🏢 Кабинет",
    )
    try:
        free_slots, busy_slots, _ = get_local_crm_slots(store, future_date)
        assert "12:00" in free_slots and "12:00" not in busy_slots, "Доставка крема не должна блокировать слот 12:00!"
        assert "15:00" in busy_slots and "15:00" not in free_slots, "Процедура должна занимать слот 15:00!"

        # exclude_phone освобождает собственный слот клиента при переносе/дополнении его же записи
        free_own, busy_own, _ = get_local_crm_slots(store, future_date, exclude_phone="+7 (900) 777-00-02")
        assert "15:00" in free_own and "15:00" not in busy_own
    finally:
        store.delete_booking(b_deliv)
        store.delete_booking(b_proc)


def test_adk_before_tool_callback_blocks_busy_booking_time():
    store = get_store("test")
    future_date = (datetime.now() + timedelta(days=5)).strftime("%Y-%m-%d")
    bid = store.add_booking(
        client_name="Занятый Слот",
        client_phone="79007770010",
        service_name="Пилинг BioRePeel",
        booking_date=future_date,
        booking_time="16:00",
        status="confirmed",
    )
    try:
        res = before_tool_callback(
            "book_cabinet_appointment",
            {
                "client_name": "Другой Клиент",
                "phone": "79007770011",
                "service": "Чистка лица",
                "booking_time": f"{future_date} в 16:00",  # именно booking_time (без appointment_time)
            },
            session_id="test_adk_slot_guard",
            business_type="test",
        )
        assert res.proceed is False, "before_tool_callback обязан блокировать занятый слот по полю booking_time!"
    finally:
        store.delete_booking(bid)


def test_cancel_booking_never_cancels_stranger_and_preserves_completed_and_other_dates():
    store = get_store("test")
    d1 = (datetime.now() + timedelta(days=4)).strftime("%Y-%m-%d")
    d2 = (datetime.now() + timedelta(days=11)).strftime("%Y-%m-%d")
    d_past = (datetime.now() - timedelta(days=10)).strftime("%Y-%m-%d")

    stranger_id = store.add_booking("Чужой Клиент", "79008880001", "Чистка лица", d1, "14:00", status="confirmed")
    comp_id = store.add_booking("Анна Постоянная", "79008880002", "Пилинг", d_past, "11:00", status="completed")
    anna_d1_id = store.add_booking("Анна Постоянная", "79008880002", "Чистка лица", d1, "16:00", status="confirmed")
    anna_d2_id = store.add_booking("Анна Постоянная", "79008880002", "Карбокситерапия", d2, "12:00", status="confirmed")

    try:
        # 1. Случайный пользователь без своих записей просит отменить запись на d1 — чужая запись НЕ должна пострадать!
        res_stranger = cancel_booking_by_ai(
            cancel_data={"phone": "79008889999", "client_name": "Случайный Гость", "booking_time": d1},
            sender_phone="79008889999",
            business_type="test",
            session_id="sess_random_guest",
        )
        assert res_stranger["cancelled_count"] == 0
        assert store.bookings.get_booking_by_id(stranger_id)["status"] == "confirmed"

        # 2. Анна отменяет ТОЛЬКО запись на d1: completed-архив и вторая запись на d2 остаются нетронутыми!
        res_anna = cancel_booking_by_ai(
            cancel_data={"phone": "79008880002", "client_name": "Анна Постоянная", "booking_time": d1},
            sender_phone="79008880002",
            business_type="test",
            session_id="sess_anna",
        )
        assert res_anna["status"] == "success"
        assert store.bookings.get_booking_by_id(anna_d1_id)["status"] == "cancelled"
        assert store.bookings.get_booking_by_id(anna_d2_id)["status"] == "confirmed", "Вторая независимая запись не должна отменяться!"
        assert store.bookings.get_booking_by_id(comp_id)["status"] == "completed", "Проведённый визит в архиве не должен становиться cancelled!"
        assert store.bookings.get_booking_by_id(stranger_id)["status"] == "confirmed"
    finally:
        for bid in (stranger_id, comp_id, anna_d1_id, anna_d2_id):
            store.delete_booking(bid)


def test_extract_cancel_json_ignores_retinol_memo_and_conditionals():
    # Памятка с [ORDER_JSON] про отмену ретинола за 4–5 дней до визита
    reply_with_order = (
        "Записала вас на жёлтый пилинг! За 4–5 дней до визита отмените средства с ретинолом.\n"
        '[ORDER_JSON]{"client_name": "Ольга", "phone": "+79001112233", "service": "Жёлтый пилинг", "booking_time": "28 ноября в 15:00"}[/ORDER_JSON]'
    )
    for fn in (extract_cancel_json, extract_cancel_json_modular):
        assert fn(reply_with_order) is None
        assert fn("Если планы изменятся, вы можете отменить запись за 24 часа до визита.") is None
        real_cancel = fn("Хорошо, ваша запись успешно отменена! Будем рады видеть вас в другой день.")
        assert real_cancel is not None and real_cancel.get("action") == "cancel"


def test_consultation_home_care_service_not_corrupted_into_product_jar():
    store = get_store("test")
    existing = {
        "id": 1,
        "service_name": "Консультация и подбор домашнего ухода",
        "notes": "🏢 Кабинет",
    }
    merged_srv, merged_notes = store.orders._merge_existing_booking_notes(
        existing, "Подбор домашнего ухода", "🏢 Кабинет"
    )
    assert "Товар:" not in merged_srv
    assert "Выдача товара:" not in merged_notes


def test_pytest_db_sandbox_is_active():
    sandbox = os.environ.get("AI_ADMIN_TEST_DB_DIR", "")
    assert sandbox and os.path.isdir(sandbox), "Песочница AI_ADMIN_TEST_DB_DIR должна быть активна в pytest!"
    g_path = os.path.abspath(get_store("gladkaya").db.db_path)
    root_g_path = os.path.abspath(Path(__file__).resolve().parent.parent / "gladkaya.db")
    assert g_path != root_g_path, "В pytest get_store('gladkaya') не должен писать в корневой боевой gladkaya.db!"
