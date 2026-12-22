# -*- coding: utf-8 -*-
"""
Фасад единого диалогового движка `services.dialog_engine` (обратная совместимость).
Реализация декомпозирована в пакет `services.dialog`:
- `locks.py`: FIFO-блокировки сессий и `DialogResult`
- `context_builder.py`: проактивное расписание, каталоги услуг/косметики, БЗ, CRM-досье
- `guardrails.py`: проверка слотов, рефлексия, защита от галлюцинаций и дат
- `handover.py`: перевод на мастера/админа и Telegram-уведомления
- `order_actions.py`: создание/отмена заявок в CRM, памятки и 152-ФЗ
- `engine.py`: главный оркестратор `process_dialog_turn`
"""

import logging

from database import get_store, store
from llm import call_yandex_gpt
from services.chat_service import check_booking_slot_availability
from services.dialog.context_builder import (
    _assemble_turn_context,
    _format_client_bookings_lines,
    _format_client_dossier_lines,
    build_client_crm_context,
    build_cosmetics_catalog_context,
    build_kb_context,
    build_proactive_schedule_context,
    build_services_catalog_context,
)
from services.dialog.engine import (
    _finalize_turn_and_journey,
    _init_turn_phone_and_logging,
    _invoke_llm_and_slots,
    _process_dialog_turn_locked,
    process_dialog_turn,
)
from services.dialog.guardrails import (
    _apply_dialog_guardrails,
    _check_slot_with_reflection,
    _guard_booking_horizon_and_past,
    _guard_hallucinated_booking,
    _is_yellow_peel_qualification_active,
    _normalize_and_enrich_order,
    _reflect_llm_correction,
    is_business_autoresponder,
    is_explicit_booking_confirmation,
    is_hallucinated_booking_confirmation,
)
from services.dialog.handover import (
    _VERBAL_HANDOVER_PATTERNS,
    _handle_human_handover,
    _handle_verbal_handover_notifications,
    get_verbal_handover_patterns,
)
from services.dialog.locks import (
    _MAX_SESSION_LOCKS,
    _SESSION_LOCKS,
    _SESSION_LOCKS_GUARD,
    DialogResult,
    _get_session_lock,
    _SessionMutex,
    get_unpause_callback_data,
)
from services.dialog.order_actions import _apply_order_and_cancel_tools
from services.telegram_service import notify_admins_telegram

logger = logging.getLogger("ai_admin")

__all__ = [
    "store",
    "get_store",
    "call_yandex_gpt",
    "check_booking_slot_availability",
    "notify_admins_telegram",
    "_SessionMutex",
    "_SESSION_LOCKS",
    "_SESSION_LOCKS_GUARD",
    "_MAX_SESSION_LOCKS",
    "_get_session_lock",
    "DialogResult",
    "get_unpause_callback_data",
    "is_explicit_booking_confirmation",
    "is_hallucinated_booking_confirmation",
    "is_business_autoresponder",
    "_VERBAL_HANDOVER_PATTERNS",
    "get_verbal_handover_patterns",
    "_is_yellow_peel_qualification_active",
    "build_proactive_schedule_context",
    "build_kb_context",
    "build_services_catalog_context",
    "build_cosmetics_catalog_context",
    "_format_client_dossier_lines",
    "_format_client_bookings_lines",
    "build_client_crm_context",
    "_handle_human_handover",
    "_assemble_turn_context",
    "_normalize_and_enrich_order",
    "_check_slot_with_reflection",
    "_reflect_llm_correction",
    "_guard_hallucinated_booking",
    "_guard_booking_horizon_and_past",
    "_apply_dialog_guardrails",
    "_handle_verbal_handover_notifications",
    "_apply_order_and_cancel_tools",
    "_init_turn_phone_and_logging",
    "_finalize_turn_and_journey",
    "_invoke_llm_and_slots",
    "process_dialog_turn",
    "_process_dialog_turn_locked",
]
