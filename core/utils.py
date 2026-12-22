# -*- coding: utf-8 -*-
"""
Фасад базовых утилит `core.utils` (обратная совместимость).
Специализированная логика вынесена в:
- `core.date_parser` (даты, время, горизонт записи)
- `core.handover_utils` (распознавание запроса человека и анпауза)
- `core.pricing_utils` (оценка цен и классификация услуг)
"""

import logging
import re
import socket
from datetime import datetime

try:
    from zoneinfo import ZoneInfo
except ImportError:
    from backports.zoneinfo import ZoneInfo

from core.date_parser import (
    _MONTHS_PREFIX_MAP,
    _SHORT_WEEKDAY_MAP,
    _WEEKDAY_MAP,
    _infer_date_with_year_rollover,
    _weekday_to_iso,
    detect_past_or_invalid_date_in_text,
    extract_all_dates_from_text,
    extract_normalized_time,
    get_booking_horizon_info,
    resolve_date_from_trial_time,
    validate_booking_date_range,
)
from core.handover_utils import (
    HANDOVER_PHRASES,
    HANDOVER_REGEX,
    HUMAN_REQUEST_REGEX,
    _HUMAN_REQUEST_FALSE_POSITIVE_RE,
    extract_last_operator_message,
    extract_unanswered_user_messages,
    is_automated_system_or_reminder_msg,
    is_handover_msg,
    is_human_handover_requested,
    is_stale_simple_greeting,
)
from core.pricing_utils import estimate_service_price, is_procedure_or_service

logger = logging.getLogger("ai_admin")
MSK_TZ = ZoneInfo("Europe/Moscow")


def get_msk_now() -> datetime:
    """Возвращает текущее местное время салона (Europe/Moscow) в виде наивного datetime."""
    return datetime.now(MSK_TZ).replace(tzinfo=None)


def sanitize_user_input(text: str) -> str:
    """Экранирует XML-теги и служебные маркеры во входящих сообщениях (защита от Prompt Injection)."""
    if not text:
        return text
    if text.startswith("<system_feedback>") and text.endswith("</system_feedback>"):
        return text
    cleaned = text.replace("<", "&lt;").replace(">", "&gt;")
    cleaned = re.sub(
        r"\[\s*(/?\s*(?:ORDER|CANCEL|CHECK|TRANSFER)[-_A-Z]*)\s*\]",
        r"(\1)",
        cleaned,
        flags=re.IGNORECASE,
    )
    return cleaned


def is_llm_error_response(text: str) -> bool:
    """Проверяет, является ли строка техническим сообщением об ошибке провайдера LLM."""
    if not text or not str(text).strip():
        return True
    s = str(text).strip().lower()
    error_prefixes = (
        "ошибка:",
        "ошибка при подключении",
        "ошибка yandexgpt",
        "ошибка deepseek",
        "ошибка openai",
        "ошибка gigachat",
        "ошибка llm",
        "ошибка модели",
        "ошибка api",
        "error:",
    )
    return s.startswith(error_prefixes)


def safe_format_welcome(template: str, first_name: str = "Клиент") -> str:
    """Безопасное форматирование приветственного сообщения (/start)."""
    safe_name = (first_name or "Клиент").strip() or "Клиент"
    if not template:
        return f"Здравствуйте, {safe_name}! Чем могу вам помочь?"
    try:
        return template.format(first_name=safe_name, name=safe_name, client_name=safe_name)
    except Exception:
        res = str(template)
        for placeholder in ("{first_name}", "{name}", "{client_name}"):
            res = res.replace(placeholder, safe_name)
        return res


def setup_ipv4_only():
    original_getaddrinfo = socket.getaddrinfo

    def ipv4_only_getaddrinfo(*args, **kwargs):
        args = list(args)
        if len(args) > 2:
            if args[2] == socket.AF_UNSPEC or args[2] == 0:
                args[2] = socket.AF_INET
        elif "family" in kwargs:
            if kwargs["family"] == socket.AF_UNSPEC or kwargs["family"] == 0:
                kwargs["family"] = socket.AF_INET
        else:
            kwargs["family"] = socket.AF_INET
        return original_getaddrinfo(*args, **kwargs)

    socket.getaddrinfo = ipv4_only_getaddrinfo


__all__ = [
    "MSK_TZ",
    "get_msk_now",
    "sanitize_user_input",
    "is_llm_error_response",
    "safe_format_welcome",
    "setup_ipv4_only",
    "_MONTHS_PREFIX_MAP",
    "_WEEKDAY_MAP",
    "_SHORT_WEEKDAY_MAP",
    "_infer_date_with_year_rollover",
    "extract_normalized_time",
    "_weekday_to_iso",
    "resolve_date_from_trial_time",
    "extract_all_dates_from_text",
    "get_booking_horizon_info",
    "validate_booking_date_range",
    "detect_past_or_invalid_date_in_text",
    "HUMAN_REQUEST_REGEX",
    "_HUMAN_REQUEST_FALSE_POSITIVE_RE",
    "is_human_handover_requested",
    "HANDOVER_PHRASES",
    "HANDOVER_REGEX",
    "is_handover_msg",
    "is_automated_system_or_reminder_msg",
    "is_stale_simple_greeting",
    "extract_unanswered_user_messages",
    "extract_last_operator_message",
    "estimate_service_price",
    "is_procedure_or_service",
]
