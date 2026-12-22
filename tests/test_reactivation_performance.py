# -*- coding: utf-8 -*-
import inspect
import time

from api.reactivation import (
    get_campaign_status_endpoint,
    get_reactivation_clients,
    get_reactivation_stats,
)
from services.reactivation.sessions import (
    build_session_match_index,
    determine_client_status,
    find_matching_sessions,
)


def test_reactivation_polling_endpoints_are_sync_to_not_block_event_loop():
    """Поллинг-ручки реактивации не должны быть async def с блокирующим CPU-кодом."""
    assert not inspect.iscoroutinefunction(get_reactivation_clients)
    assert not inspect.iscoroutinefunction(get_reactivation_stats)
    assert not inspect.iscoroutinefunction(get_campaign_status_endpoint)


def test_session_match_index_equivalence():
    """Индексированный поиск сессий должен давать тот же результат, что и линейный."""
    all_sessions = {
        "whatsapp_79001112233@c.us": [{"role": "assistant", "text": "Привет"}],
        "max_personal_79004445566": [{"role": "user", "text": "Здравствуйте"}],
        "max_personal_612583943": [{"role": "user", "text": "Хочу записаться"}],
        "maxbot_gladkaya_998877": [],
        "tg_gladkaya_12345": [],
    }
    states_cache = {
        "whatsapp_79001112233@c.us": {"phone": "79001112233", "ai_paused": False},
        "max_personal_79004445566": {"real_phone": "79004445566", "ai_paused": True},
        "max_personal_612583943": {"phone": "+7 (900) 777-88-99", "chat_id": "612583943"},
        "maxbot_gladkaya_998877": {"client_phone": "89003332211"},
        "tg_gladkaya_12345": {"chat_id": "12345"},
    }
    index = build_session_match_index(all_sessions, states_cache)

    test_phones = [
        "+7 (900) 111-22-33",
        "89004445566",
        "79007778899",
        "+7 900 333-22-11",
        "12345",
        "79990000000",
    ]
    for phone in test_phones:
        expected = find_matching_sessions(phone, all_sessions=all_sessions, states_cache=states_cache)
        actual = find_matching_sessions(
            phone, all_sessions=all_sessions, states_cache=states_cache, session_index=index
        )
        assert sorted(actual) == sorted(expected), f"Mismatch for {phone}: {actual} != {expected}"

        st_expected = determine_client_status(
            phone, "", set(), all_sessions, states_cache=states_cache, business_type="gladkaya"
        )
        st_actual = determine_client_status(
            phone,
            "",
            set(),
            all_sessions,
            states_cache=states_cache,
            business_type="gladkaya",
            session_index=index,
            matching_sessions=actual,
        )
        assert st_actual == st_expected


def test_session_match_index_scales_sublinearly():
    """250 клиентов x 400 сессий с индексом должны отрабатывать быстрее 0.5 секунды."""
    all_sessions = {f"max_personal_7900{i:07d}": [{"role": "user", "text": "hi"}] for i in range(400)}
    states_cache = {
        f"max_personal_7900{i:07d}": {"real_phone": f"7900{i:07d}", "ai_paused": (i % 10 == 0)}
        for i in range(400)
    }
    index = build_session_match_index(all_sessions, states_cache)

    dummy_store = object()
    t0 = time.perf_counter()
    for i in range(250):
        phone = f"+7 (900) {i:03d}-{(i * 7) % 100:02d}-{(i * 13) % 100:02d}"
        matching = find_matching_sessions(
            phone,
            all_sessions=all_sessions,
            target_store=dummy_store,
            states_cache=states_cache,
            session_index=index,
        )
        determine_client_status(
            phone,
            "",
            set(),
            all_sessions,
            target_store=dummy_store,
            states_cache=states_cache,
            business_type="gladkaya",
            prefer_channel="max_personal",
            session_index=index,
            matching_sessions=matching,
        )
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.5, f"Too slow: {elapsed:.3f}s"
