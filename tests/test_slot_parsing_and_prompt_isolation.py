# -*- coding: utf-8 -*-
"""
tests/test_slot_parsing_and_prompt_isolation.py — Регрессионный тест:
1. Парсинг падежных форм дней недели («на среду», «в пятницу», «на субботу» и др.)
2. Отсутствие хардкода занятых часов («во вторник 18:00 занято») в промпте расписания
3. Корректное добавление запрошенного дня недели (среда) в расписание
"""

import pytest
from datetime import datetime, timedelta
from core.utils import resolve_date_from_trial_time, get_msk_now
from agent_manager import agent_manager
from database import get_store
from services.dialog_engine import build_proactive_schedule_context


def test_resolve_date_russian_cases():
    now = get_msk_now()
    
    test_cases = [
        ("запишите на среду на 14:00 на самую дешевую процедуру", 2),
        ("на четверг в 15:00", 3),
        ("в пятницу на 12:00", 4),
        ("на субботу в 11:00", 5),
        ("на воскресенье", 6),
        ("в понедельник в 10:00", 0),
        ("на вторник в 18:00", 1),
        ("в ср на 14:00", 2),
        ("в чт на 16:00", 3),
        ("в пт в 12", 4),
        ("в сб на 10", 5),
    ]

    for phrase, expected_wd in test_cases:
        resolved = resolve_date_from_trial_time(phrase)
        assert resolved is not None, f"Failed to parse date from '{phrase}'"
        dt = datetime.strptime(resolved, "%Y-%m-%d")
        assert dt.weekday() == expected_wd, f"Expected weekday {expected_wd} for '{phrase}', got {dt.weekday()} ({resolved})"


def test_proactive_schedule_prompt_no_hardcoded_busy_slots():
    test_store = get_store("test")
    test_agent = agent_manager.get_agent("test")

    # 1. Запрос на среду — среда ОБЯЗАТЕЛЬНО должна попасть в расписание
    user_msg_wed = "запишите на среду на 14:00 на самую дешевую процедуру"
    ctx_wed = build_proactive_schedule_context(
        test_agent,
        business_type="test",
        store=test_store,
        user_message=user_msg_wed
    )
    assert "среда" in ctx_wed.lower(), f"Среда должна присутствовать в расписании, got: {ctx_wed}"
    assert "14:00" in ctx_wed, "Слот 14:00 должен быть доступен в расписании"

    # 2. Проверяем, что в промпте нет захардкоженного примера про занятый вторник 18:00
    assert "во вторник 18:00 занято" not in ctx_wed
    assert "время 18:00 во вторник уже занято" not in ctx_wed

    # 3. Запрос на завтра на 18:00 при свободном графике
    user_msg_tue = "Запишите на биоплазму Гиги на завтра, на 18 00"
    ctx_tue = build_proactive_schedule_context(
        test_agent,
        business_type="test",
        store=test_store,
        user_message=user_msg_tue
    )
    # Слот 18:00 должен быть в свободных окнах
    assert "18:00" in ctx_tue
    assert "во вторник 18:00 занято" not in ctx_tue
