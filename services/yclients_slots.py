"""
Чтение доступных временных слотов из публичного виджета онлайн-записи YClients.

Используется для синхронизации свободных окон (Read-Only) без Partner Token:
AIDA получает реальные свободные слоты мастера из YClients и объединяет их
с бронями в локальной CRM (чтобы исключить овербукинг).
"""

import logging
import threading
import time
from typing import Optional

import httpx

from core.circuit_breaker import CircuitBreaker, CircuitBreakerOpenException
from core.config import (
    YCLIENTS_BUSINESS_TYPES,
    YCLIENTS_LOCATION_ID,
    YCLIENTS_SERVICE_ID,
    YCLIENTS_SLOTS_CACHE_TTL,
    YCLIENTS_SLOTS_ENABLED,
    YCLIENTS_STAFF_ID,
    YCLIENTS_WIDGET_BEARER,
    YCLIENTS_WIDGET_ORIGIN,
)

logger = logging.getLogger("ai_admin")

YCLIENTS_SEARCH_TIMESLOTS_URL = "https://platform.yclients.com/api/v1/b2c/booking/availability/search-timeslots"

_cache_lock = threading.Lock()
_slots_cache: dict[tuple[int, int, int, str], tuple[float, list[str]]] = {}

yclients_breaker = CircuitBreaker(
    name="yclients_public_slots",
    failure_threshold=3,
    recovery_timeout=60.0,
)


def clear_yclients_slots_cache() -> None:
    """Очищает кэш слотов YClients (используется в тестах и при принудительном обновлении)."""
    with _cache_lock:
        _slots_cache.clear()


def is_yclients_slots_configured(business_type: str = "gladkaya") -> bool:
    """Проверяет, включено и настроено ли чтение слотов YClients для данного направления."""
    if not YCLIENTS_SLOTS_ENABLED:
        return False
    biz = (business_type or "gladkaya").strip().lower()
    if YCLIENTS_BUSINESS_TYPES and biz not in YCLIENTS_BUSINESS_TYPES:
        return False
    return bool(YCLIENTS_LOCATION_ID and YCLIENTS_STAFF_ID and YCLIENTS_SERVICE_ID and YCLIENTS_WIDGET_BEARER)


def _request_timeslots(
    date_str: str,
    location_id: int,
    staff_id: int,
    service_id: int,
    widget_origin: str,
    widget_bearer: str,
) -> list[str]:
    """Выполняет HTTP-запрос к публичному API виджета YClients и возвращает отсортированный список HH:MM."""
    headers = {
        "accept": "application/json, text/plain, */*",
        "authorization": f"Bearer {widget_bearer}",
        "content-type": "application/json",
        "origin": widget_origin,
        "referer": f"{widget_origin}/",
        "user-agent": "Mozilla/5.0",
    }
    payload = {
        "context": {"location_id": location_id},
        "filter": {
            "date": date_str,
            "records": [
                {
                    "staff_id": staff_id,
                    "attendance_service_items": [{"type": "service", "id": service_id}],
                }
            ],
        },
    }

    with httpx.Client(trust_env=False, timeout=5.0) as client:
        resp = client.post(YCLIENTS_SEARCH_TIMESLOTS_URL, headers=headers, json=payload)
        resp.raise_for_status()
        body = resp.json()

    raw_items = body.get("data") or []
    times: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        attrs = item.get("attributes") or {}
        if not attrs.get("is_bookable", True):
            continue
        t = str(attrs.get("time") or "").strip()
        if len(t) >= 5 and ":" in t:
            hhmm = t[:5]
            if hhmm not in seen:
                seen.add(hhmm)
                times.append(hhmm)
    times.sort()
    return times


def fetch_yclients_bookable_times(
    date_str: str,
    business_type: str = "gladkaya",
) -> Optional[list[str]]:
    """
    Возвращает список доступных для записи слотов (['10:10', '11:00', ...]) из YClients на дату date_str.
    Возвращает None, если интеграция выключена, не настроена или произошёл сетевой сбой (безопасный fallback).
    """
    if not is_yclients_slots_configured(business_type):
        return None

    cache_key = (YCLIENTS_LOCATION_ID, YCLIENTS_STAFF_ID, YCLIENTS_SERVICE_ID, date_str)
    now = time.time()
    ttl = max(5, YCLIENTS_SLOTS_CACHE_TTL)

    with _cache_lock:
        cached = _slots_cache.get(cache_key)
        if cached and (now - cached[0]) < ttl:
            return list(cached[1])

    try:
        times = yclients_breaker.call(
            _request_timeslots,
            date_str,
            YCLIENTS_LOCATION_ID,
            YCLIENTS_STAFF_ID,
            YCLIENTS_SERVICE_ID,
            YCLIENTS_WIDGET_ORIGIN,
            YCLIENTS_WIDGET_BEARER,
        )
    except CircuitBreakerOpenException as exc:
        logger.warning(f"[YClientsSlots] Circuit open for {date_str}: {exc}")
        return None
    except Exception as exc:
        logger.warning(f"[YClientsSlots] Failed to fetch slots for {date_str}: {exc}")
        return None

    with _cache_lock:
        _slots_cache[cache_key] = (time.time(), list(times))

    return times
